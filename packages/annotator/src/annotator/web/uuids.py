"""UUIDs deterministas por proyecto/usuario y validadores de slugs.

Los UUID se derivan con uuid5 (no aleatorios) para poder recomputarlos y
validarlos al cargar un config.yaml: un archivo corrupto o editado a mano se
detecta antes de servir cualquier dato. Cada proyecto usa su propio
project_uuid como namespace para sus usuarios, asi que el mismo `user` string
en dos proyectos distintos nunca produce el mismo UUID (no hay registro
global de usuarios).
"""

from __future__ import annotations

import re
import uuid

# Constante fija, generada una sola vez. No cambiar: cambiarla invalidaria
# todos los UUID de proyecto/usuario ya emitidos.
NAMESPACE_ANNOTATOR = uuid.UUID("d1e5b4a0-6b1e-4e9a-9b0a-3f9a6c9b7a11")

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def compute_project_uuid(url_slug: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE_ANNOTATOR, f"project:{url_slug}")


def compute_user_uuid(project_uuid: uuid.UUID, user_id: str) -> uuid.UUID:
    return uuid.uuid5(project_uuid, f"user:{user_id}")


def is_valid_slug(value: str) -> bool:
    return bool(SLUG_RE.match(value))


def validate_slug(value: str, field: str) -> str:
    if not is_valid_slug(value):
        raise ValueError(
            f"{field} invalido: {value!r}. Debe cumplir {SLUG_RE.pattern} "
            "(minusculas, digitos, guion y guion bajo, empieza con alfanumerico)."
        )
    return value
