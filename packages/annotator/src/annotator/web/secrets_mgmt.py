"""Helpers puros (sin FastAPI ni argparse) para armar/rotar links magicos de
usuario. Compartidos por `annotator-init`/`annotator-links` (CLI) y por las
rutas del dashboard de administracion (`/admin/users/{user_id}/link` y
`/rotate-secret`), para que exista una sola implementacion de cada operacion.
"""

from __future__ import annotations

import os
import secrets as secrets_module
from pathlib import Path

import yaml

from .registry import ProjectRecord, secret_fingerprint


def build_magic_link(base_url: str, url_slug: str, secret: str) -> str:
    return f"{base_url.rstrip('/')}/{url_slug}/?token={secret}"


def generate_secret() -> str:
    return secrets_module.token_urlsafe(32)


def get_user_secret(project: ProjectRecord, user_id: str) -> str:
    """Lee el secret vigente de un usuario directamente del secrets.yaml en
    disco (no del ProjectRecord resuelto, que solo indexa por secret -> user,
    no al reves)."""
    if user_id not in project.users:
        raise KeyError(f"usuario desconocido: {user_id!r}")
    with open(project.secrets_path, "rt", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    secret = (doc.get("secrets") or {}).get(user_id)
    if not secret:
        raise KeyError(f"{project.secrets_path}: sin secret para {user_id!r}")
    return secret


def rotate_user_secret(project: ProjectRecord, user_id: str) -> str:
    """Genera un secret nuevo para `user_id` y reescribe su entrada en el
    secrets.yaml del proyecto (escritura atomica: tmp + os.replace), sin
    tocar las entradas de los demas usuarios. Devuelve el secret nuevo.

    No requiere reiniciar el servidor: el hot-reload del registry recoge el
    mtime cambiado en el proximo request, y cualquier cookie de sesion ya
    emitida con el secret viejo deja de validar automaticamente (ver
    web/auth.py).
    """
    if user_id not in project.users:
        raise KeyError(f"usuario desconocido: {user_id!r}")

    with open(project.secrets_path, "rt", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}

    new_secret = generate_secret()
    doc.setdefault("secrets", {})[user_id] = new_secret

    tmp_path = project.secrets_path.with_name(project.secrets_path.name + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(doc, fh, sort_keys=False)
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, project.secrets_path)

    return new_secret


def get_or_create_cookie_signing_key(projects_dir: Path) -> bytes:
    """La clave con la que se firman TODAS las cookies de sesion de TODOS los
    proyectos servidos desde `projects_dir`. Se genera una sola vez; en
    arranques posteriores se reutiliza tal cual (regenerarla invalida todas
    las sesiones activas -- documentado en el README como accion manual)."""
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
