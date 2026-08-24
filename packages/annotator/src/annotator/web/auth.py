"""Magic-link login + signed-cookie session.

Flow: `GET /{slug}/?token=<secret>` validates the token against the project,
provisions the user's workspace if needed, saves a "grant" in a signed
cookie (itsdangerous), and redirects to the same URL without the `token` in
the query string. Later requests authenticate with just the cookie.

The cookie doesn't store the raw secret, it stores its fingerprint
(sha256[:16]). Every request compares that fingerprint against the user's
*current* fingerprint in the registry -- if an admin rotates the secret, the
old session stops validating on the very next request, with no session
blacklist needed.

Every authentication failure returns a generic message (404/401/403) that
doesn't distinguish the exact cause (nonexistent project vs. invalid token
vs. expired session), so as not to give hints to anyone trying to enumerate
projects or users.
"""

from __future__ import annotations

import uuid as uuid_mod
from dataclasses import dataclass
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired

from .registry import ProjectRecord, ProjectRegistry, UserRecord, secret_fingerprint
from .workspace import ensure_user_workspace

COOKIE_NAME = "annotator_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
MAX_GRANTS = 20

_GENERIC_AUTH_ERROR = "Invalid link, expired link, or expired session. Ask your administrator for a new link."


@dataclass
class Identity:
    project: ProjectRecord
    user: UserRecord


class TokenRedirect(Exception):
    """Short-circuits a FastAPI dependency with a 303 + Set-Cookie instead
    of the normal response flow. Caught by an exception_handler in
    web/app.py."""

    def __init__(self, url: str, cookie_value: str, cookie_secure: bool, max_age: int = SESSION_MAX_AGE):
        super().__init__(url)
        self.url = url
        self.cookie_value = cookie_value
        self.cookie_secure = cookie_secure
        self.max_age = max_age


def get_registry(request: Request) -> ProjectRegistry:
    """Just returns the live registry -- it's kept fresh by a background
    task (see web/app.py's `_lifespan`/`_refresh_and_evict`), not refreshed
    on every request anymore. Config/secret changes on disk show up here
    within REFRESH_INTERVAL_SECONDS, not necessarily on the very next
    request."""
    return request.app.state.registry


def _strip_token_from_url(request: Request) -> str:
    remaining = [(k, v) for k, v in request.query_params.multi_items() if k != "token"]
    query = urlencode(remaining)
    return str(request.url.replace(query=query))


def _read_grants(request: Request) -> dict:
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return {}
    try:
        payload = request.app.state.cookie_serializer.loads(raw, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return {}
    grants = payload.get("grants")
    return grants if isinstance(grants, dict) else {}


def _prune_grants(grants: dict) -> dict:
    if len(grants) <= MAX_GRANTS:
        return grants
    # dict preserves insertion order; the oldest ones are dropped.
    excess = len(grants) - MAX_GRANTS
    for key in list(grants)[:excess]:
        del grants[key]
    return grants


def resolve_identity(
    slug: str, request: Request, registry: ProjectRegistry = Depends(get_registry)
) -> Identity:
    project = registry.get_project(slug)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")

    token = request.query_params.get("token")
    if token:
        user_id = project.user_id_by_secret.get(token)
        if user_id is None:
            raise HTTPException(status_code=403, detail=_GENERIC_AUTH_ERROR)
        user = project.users[user_id]
        ensure_user_workspace(project, user)

        grants = _read_grants(request)
        grants[str(project.uuid)] = {
            "user_uuid": str(user.uuid),
            "secret_fp": secret_fingerprint(token),
        }
        grants = _prune_grants(grants)
        cookie_value = request.app.state.cookie_serializer.dumps({"v": 1, "grants": grants})
        raise TokenRedirect(
            url=_strip_token_from_url(request),
            cookie_value=cookie_value,
            cookie_secure=request.app.state.cookie_secure,
        )

    grants = _read_grants(request)
    grant = grants.get(str(project.uuid))
    if grant is not None:
        try:
            user_uuid = uuid_mod.UUID(str(grant.get("user_uuid")))
        except (ValueError, TypeError, AttributeError):
            user_uuid = None
        if user_uuid is not None:
            user = project.users_by_uuid.get(user_uuid)
            if user is not None and project.secret_fp_by_user.get(user.user_id) == grant.get("secret_fp"):
                ensure_user_workspace(project, user)
                return Identity(project=project, user=user)

    if project.group:
        for peer_project in registry.projects_in_group(project.group):
            if peer_project.uuid == project.uuid:
                continue
            peer_grant = grants.get(str(peer_project.uuid))
            if not peer_grant:
                continue
            try:
                peer_user_uuid = uuid_mod.UUID(str(peer_grant.get("user_uuid")))
            except (ValueError, TypeError, AttributeError):
                continue
            peer_user = peer_project.users_by_uuid.get(peer_user_uuid)
            if peer_user is None or peer_project.secret_fp_by_user.get(peer_user.user_id) != peer_grant.get("secret_fp"):
                continue

            if peer_user.user_id in project.users:
                target_user = project.users[peer_user.user_id]
                ensure_user_workspace(project, target_user)
                return Identity(project=project, user=target_user)
            else:
                raise HTTPException(
                    status_code=403,
                    detail=f"Acceso denegado: el usuario '{peer_user.user_id}' no está registrado en el proyecto '{project.url}' del grupo '{project.group}'.",
                )

    raise HTTPException(status_code=401, detail=_GENERIC_AUTH_ERROR)


def require_admin(identity: Identity = Depends(resolve_identity)) -> Identity:
    if not identity.user.is_admin:
        raise HTTPException(status_code=403, detail="Project administrators only.")
    return identity
