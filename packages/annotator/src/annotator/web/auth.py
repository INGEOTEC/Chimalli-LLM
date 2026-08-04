"""Login por link magico + sesion en cookie firmada.

Flujo: `GET /{slug}/?token=<secret>` valida el token contra el proyecto,
aprovisiona el workspace del usuario si hace falta, guarda un "grant" en una
cookie firmada (itsdangerous) y redirige a la misma URL sin el `token` en el
query string. Requests posteriores se autentican solo con la cookie.

La cookie no guarda el secret en crudo, guarda su fingerprint (sha256[:16]).
En cada request se compara ese fingerprint contra el fingerprint *actual* del
usuario en el registry -- si un admin rota el secret, la sesion vieja deja de
validar en el siguiente request, sin necesidad de una blacklist de sesiones.

Todos los fallos de autenticacion devuelven un mensaje generico (404/401/403)
que no distingue la causa exacta (proyecto inexistente vs. token invalido vs.
sesion expirada), para no darle pistas a quien intente enumerar proyectos o
usuarios.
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
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 dias
MAX_GRANTS = 20

_GENERIC_AUTH_ERROR = "Link invalido, expirado, o sesion vencida. Pide un link nuevo a tu administrador."


@dataclass
class Identity:
    project: ProjectRecord
    user: UserRecord


class TokenRedirect(Exception):
    """Cortocircuita una dependency de FastAPI con un 303 + Set-Cookie en vez
    del flujo normal de respuesta. Capturada por un exception_handler en
    web/app.py."""

    def __init__(self, url: str, cookie_value: str, cookie_secure: bool, max_age: int = SESSION_MAX_AGE):
        super().__init__(url)
        self.url = url
        self.cookie_value = cookie_value
        self.cookie_secure = cookie_secure
        self.max_age = max_age


def get_registry(request: Request) -> ProjectRegistry:
    registry: ProjectRegistry = request.app.state.registry
    changed = registry.refresh()
    if changed:
        # Un proyecto/usuario que desaparecio del config no debe dejar su
        # AnnotationState (y el file handle logico que implica) vivo en el
        # StateCache indefinidamente.
        request.app.state.state_cache.evict_keys_not_in(registry.live_project_user_keys())
    return registry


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
    # dict preserva orden de insercion; se descartan las mas viejas.
    excess = len(grants) - MAX_GRANTS
    for key in list(grants)[:excess]:
        del grants[key]
    return grants


def resolve_identity(
    slug: str, request: Request, registry: ProjectRegistry = Depends(get_registry)
) -> Identity:
    project = registry.get_project(slug)
    if project is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")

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
    if grant is None:
        raise HTTPException(status_code=401, detail=_GENERIC_AUTH_ERROR)

    try:
        user_uuid = uuid_mod.UUID(str(grant.get("user_uuid")))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=401, detail=_GENERIC_AUTH_ERROR)

    user = project.users_by_uuid.get(user_uuid)
    if user is None:
        raise HTTPException(status_code=401, detail=_GENERIC_AUTH_ERROR)
    if project.secret_fp_by_user.get(user.user_id) != grant.get("secret_fp"):
        raise HTTPException(status_code=401, detail=_GENERIC_AUTH_ERROR)

    ensure_user_workspace(project, user)
    return Identity(project=project, user=user)


def require_admin(identity: Identity = Depends(resolve_identity)) -> Identity:
    if not identity.user.is_admin:
        raise HTTPException(status_code=403, detail="Solo administradores del proyecto.")
    return identity
