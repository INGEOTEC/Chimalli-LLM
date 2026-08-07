"""Pure helpers (no FastAPI, no argparse) to build/rotate a user's magic
link. Shared by `annotator-init`/`annotator-links` (CLI) and by the admin
dashboard's routes (`/admin/users/{user_id}/link` and `/rotate-secret`), so
there's a single implementation of each operation.
"""

from __future__ import annotations

import os
import secrets as secrets_module
from pathlib import Path

import tomlkit

from .registry import ProjectRecord, secret_fingerprint


def build_magic_link(base_url: str, url_slug: str, secret: str) -> str:
    return f"{base_url.rstrip('/')}/{url_slug}/?token={secret}"


def generate_secret() -> str:
    return secrets_module.token_urlsafe(32)


def get_user_secret(project: ProjectRecord, user_id: str) -> str:
    """Reads a user's current secret directly from secrets.toml on disk
    (not from the resolved ProjectRecord, which only indexes secret -> user,
    not the other way around)."""
    if user_id not in project.users:
        raise KeyError(f"unknown user: {user_id!r}")
    with open(project.secrets_path, "rt", encoding="utf-8") as fh:
        doc = tomlkit.parse(fh.read())
    secret = (doc.get("secrets") or {}).get(user_id)
    if not secret:
        raise KeyError(f"{project.secrets_path}: no secret for {user_id!r}")
    return secret


def rotate_user_secret(project: ProjectRecord, user_id: str) -> str:
    """Generates a new secret for `user_id` and rewrites its entry in the
    project's secrets.toml (atomic write: tmp + os.replace), without
    touching the other users' entries. Returns the new secret.

    Doesn't require restarting the server: the registry's hot-reload picks
    up the changed mtime on the next request, and any session cookie already
    issued with the old secret automatically stops validating (see
    web/auth.py).
    """
    if user_id not in project.users:
        raise KeyError(f"unknown user: {user_id!r}")

    with open(project.secrets_path, "rt", encoding="utf-8") as fh:
        doc = tomlkit.parse(fh.read())

    new_secret = generate_secret()
    secrets_table = doc.get("secrets")
    if secrets_table is None:
        secrets_table = tomlkit.table()
        doc["secrets"] = secrets_table
    secrets_table[user_id] = new_secret

    tmp_path = project.secrets_path.with_name(project.secrets_path.name + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(tomlkit.dumps(doc))
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, project.secrets_path)

    return new_secret


def get_or_create_cookie_signing_key(projects_dir: Path) -> bytes:
    """The key used to sign EVERY session cookie for EVERY project served
    from `projects_dir`. Generated once; reused as-is on later startups
    (regenerating it invalidates every active session -- documented in the
    README as a manual action)."""
    key_path = projects_dir / ".cookie_signing_key"
    if key_path.exists():
        return key_path.read_bytes()
    key = secrets_module.token_hex(32).encode("ascii")
    tmp_path = key_path.with_name(key_path.name + ".tmp")
    tmp_path.write_bytes(key)
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, key_path)
    return key


__all__ = [
    "build_magic_link",
    "generate_secret",
    "get_user_secret",
    "rotate_user_secret",
    "get_or_create_cookie_signing_key",
    "secret_fingerprint",
]
