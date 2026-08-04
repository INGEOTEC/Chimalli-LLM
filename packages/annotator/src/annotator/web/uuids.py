"""Deterministic per-project/user UUIDs and slug validators.

UUIDs are derived with uuid5 (not random) so they can be recomputed and
validated when a config.yaml loads: a corrupted or hand-edited file is
caught before any data is served. Each project uses its own project_uuid as
the namespace for its users, so the same `user` string in two different
projects never produces the same UUID (there's no global user registry).
"""

from __future__ import annotations

import re
import uuid

# Fixed constant, generated once. Do not change: changing it would
# invalidate every project/user UUID already issued.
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
            f"invalid {field}: {value!r}. Must match {SLUG_RE.pattern} "
            "(lowercase, digits, hyphen and underscore, starts with alphanumeric)."
        )
    return value
