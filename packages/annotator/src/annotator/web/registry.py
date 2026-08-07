"""Project registry: loads/validates the <slug>.config.toml +
<slug>.secrets.toml pairs from --projects-dir, and exposes cheap lookups by
slug/uuid.

`ProjectRegistry.refresh()` is called at the start of every request (see
web/auth.py); it does a cheap scandir of --projects-dir and only re-parses
the pairs whose mtime changed since the last refresh. Swapping the live
dict is atomic under a short lock; TOML parsing/validation never happens
inside the lock.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import uuid as uuid_mod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomlkit

from .outputs import OutputColumnConfig, OutputColumnError, OutputKind, parse_output_columns
from .rendering import HANDLER_REGISTRY
from .rendering.types import ColumnTypeConfig, HandlerKind, parse_column_types
from .uuids import compute_project_uuid, compute_user_uuid, is_valid_slug

logger = logging.getLogger("annotator.registry")

CONFIG_SUFFIX = ".config.toml"
SECRETS_SUFFIX = ".secrets.toml"
LEGACY_CONFIG_SUFFIX = ".config.yaml"
LEGACY_SECRETS_SUFFIX = ".secrets.yaml"

VALID_THEMES = {"dark-sidebar", "light", "high-contrast", "solarized"}
VALID_LAYOUTS = {"stacked", "side-by-side", "sidebar-right"}
DEFAULT_THEME = "dark-sidebar"
DEFAULT_LAYOUT = "stacked"


def secret_fingerprint(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class UserRecord:
    user_id: str
    name: str
    uuid: uuid_mod.UUID
    is_admin: bool
    workdir: Path
    data_csv: Path


@dataclass(frozen=True)
class ProjectRecord:
    url: str
    name: str
    uuid: uuid_mod.UUID
    input_csv: Path
    sample_columns: list[str]
    display_columns: list[str]
    column_labels: dict[str, str]
    output_columns: list[OutputColumnConfig]
    column_types: dict[str, ColumnTypeConfig]
    theme: str
    layout: str
    users: dict[str, UserRecord]
    users_by_uuid: dict[uuid_mod.UUID, UserRecord] = field(repr=False)
    user_id_by_secret: dict[str, str] = field(repr=False)
    secret_fp_by_user: dict[str, str] = field(repr=False)
    workdir: Path = field(repr=False)
    render_cache_dir: Path = field(repr=False)
    config_path: Path = field(repr=False)
    secrets_path: Path = field(repr=False)

    def list_annotator_csvs(self) -> dict[str, Path]:
        return {u.user_id: u.data_csv for u in self.users.values()}


class ProjectConfigError(ValueError):
    """Invalid config/secrets -- the whole project doesn't get mounted."""


def _load_toml(path: Path) -> dict[str, Any]:
    with open(path, "rt", encoding="utf-8") as fh:
        data = tomlkit.parse(fh.read())
    return data


def load_project(
    config_path: Path, secrets_path: Path, workdir_root: Path
) -> ProjectRecord:
    """Loads and validates a config/secrets pair. Raises ProjectConfigError
    if the whole project must be rejected (invalid project uuid, secrets
    don't match, invalid url/slugs). Individual users with an invalid uuid
    are dropped with a warning, they don't bring down the whole project.
    """
    config = _load_toml(config_path)
    secrets_doc = _load_toml(secrets_path)

    url = config.get("url")
    if not url or not is_valid_slug(url):
        raise ProjectConfigError(f"{config_path}: invalid or missing 'url': {url!r}")

    expected_project_uuid = compute_project_uuid(url)
    config_uuid_raw = config.get("uuid")
    try:
        config_uuid = uuid_mod.UUID(str(config_uuid_raw))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProjectConfigError(f"{config_path}: invalid 'uuid': {config_uuid_raw!r}") from exc
    if config_uuid != expected_project_uuid:
        raise ProjectConfigError(
            f"{config_path}: uuid doesn't match the expected uuid5(url={url!r}) "
            f"({expected_project_uuid}); config is corrupted or was hand-edited."
        )

    secrets_project_uuid_raw = secrets_doc.get("project_uuid")
    try:
        secrets_project_uuid = uuid_mod.UUID(str(secrets_project_uuid_raw))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProjectConfigError(
            f"{secrets_path}: invalid 'project_uuid': {secrets_project_uuid_raw!r}"
        ) from exc
    if secrets_project_uuid != expected_project_uuid:
        raise ProjectConfigError(
            f"{secrets_path}: project_uuid doesn't match {config_path}'s; "
            "is this the secrets.yaml of a different project?"
        )

    secrets_map = secrets_doc.get("secrets") or {}
    if not isinstance(secrets_map, dict):
        raise ProjectConfigError(f"{secrets_path}: 'secrets' must be a user -> token mapping")

    dataset = config.get("dataset") or {}
    input_csv = dataset.get("input_csv")
    if not input_csv:
        raise ProjectConfigError(f"{config_path}: missing dataset.input_csv")
    sample_columns = list(dataset.get("sample_columns") or [])
    if not sample_columns:
        raise ProjectConfigError(f"{config_path}: dataset.sample_columns cannot be empty")
    display_columns = list(dataset.get("display_columns") or sample_columns)
    column_labels = dict(dataset.get("column_labels") or {})
    column_types = parse_column_types(dataset.get("column_types"))
    for col, cfg in column_types.items():
        name = cfg.plugin if cfg.kind is HandlerKind.PLUGIN else cfg.kind.value
        if name not in HANDLER_REGISTRY:
            raise ProjectConfigError(
                f"{config_path}: dataset.column_types.{col} references an unknown "
                f"handler: {name!r}"
            )

    try:
        output_columns = parse_output_columns(dataset.get("output_columns"))
    except OutputColumnError as exc:
        raise ProjectConfigError(f"{config_path}: {exc}") from exc
    if not output_columns:
        raise ProjectConfigError(f"{config_path}: dataset.output_columns cannot be empty")

    reserved = set(sample_columns) | set(display_columns)
    claimed: dict[str, str] = {}
    for col in output_columns:
        for field_name in (col.name, col.datetime_column):
            if field_name in reserved:
                raise ProjectConfigError(
                    f"{config_path}: output column {col.name!r} uses {field_name!r}, "
                    "which collides with a sample/display column"
                )
            if field_name in claimed:
                raise ProjectConfigError(
                    f"{config_path}: output columns {col.name!r} and {claimed[field_name]!r} "
                    f"both claim the CSV column {field_name!r}"
                )
            claimed[field_name] = col.name
        if col.kind is OutputKind.BBOX:
            if col.source_column not in display_columns:
                raise ProjectConfigError(
                    f"{config_path}: output column {col.name!r} (bbox) source_column "
                    f"{col.source_column!r} must be one of dataset.display_columns"
                )
            source_cfg = column_types.get(col.source_column)
            if source_cfg is None or source_cfg.kind is not HandlerKind.IMAGE:
                raise ProjectConfigError(
                    f"{config_path}: output column {col.name!r} (bbox) source_column "
                    f"{col.source_column!r} must have column_types.{col.source_column}.kind = \"image\""
                )

    ui = config.get("ui") or {}
    theme = ui.get("theme", DEFAULT_THEME)
    if theme not in VALID_THEMES:
        logger.warning("%s: unknown ui.theme (%r), using %r", config_path, theme, DEFAULT_THEME)
        theme = DEFAULT_THEME
    layout = ui.get("layout", DEFAULT_LAYOUT)
    if layout not in VALID_LAYOUTS:
        logger.warning("%s: unknown ui.layout (%r), using %r", config_path, layout, DEFAULT_LAYOUT)
        layout = DEFAULT_LAYOUT

    admins_raw = set(config.get("admins") or [])

    project_workdir = workdir_root / url
    render_cache_dir = project_workdir / ".render_cache"

    raw_users = config.get("users") or []
    if not raw_users:
        raise ProjectConfigError(f"{config_path}: 'users' cannot be empty")

    users: dict[str, UserRecord] = {}
    users_by_uuid: dict[uuid_mod.UUID, UserRecord] = {}
    user_id_by_secret: dict[str, str] = {}
    secret_fp_by_user: dict[str, str] = {}

    for entry in raw_users:
        user_id = entry.get("user")
        name = entry.get("name") or user_id
        uuid_raw = entry.get("uuid")
        if not user_id or not is_valid_slug(user_id):
            logger.warning("%s: user with invalid 'user', dropped: %r", config_path, user_id)
            continue
        expected_user_uuid = compute_user_uuid(expected_project_uuid, user_id)
        try:
            user_uuid = uuid_mod.UUID(str(uuid_raw))
        except (ValueError, TypeError, AttributeError):
            logger.warning(
                "%s: user %r has an invalid uuid (%r), dropped", config_path, user_id, uuid_raw
            )
            continue
        if user_uuid != expected_user_uuid:
            logger.warning(
                "%s: user %r uuid doesn't match the expected one (%s != %s), dropped",
                config_path, user_id, user_uuid, expected_user_uuid,
            )
            continue
        secret = secrets_map.get(user_id)
        if not secret:
            logger.warning(
                "%s: user %r has no secret in %s, dropped", config_path, user_id, secrets_path
            )
            continue

        user_workdir = project_workdir / "users" / user_id
        record = UserRecord(
            user_id=user_id,
            name=name,
            uuid=user_uuid,
            is_admin=user_id in admins_raw,
            workdir=user_workdir,
            data_csv=user_workdir / "data.csv",
        )
        users[user_id] = record
        users_by_uuid[user_uuid] = record
        user_id_by_secret[secret] = user_id
        secret_fp_by_user[user_id] = secret_fingerprint(secret)

    if not users:
        raise ProjectConfigError(f"{config_path}: no valid users after validation")

    unknown_admins = admins_raw - set(users)
    if unknown_admins:
        logger.warning("%s: ignoring unknown admins: %s", config_path, sorted(unknown_admins))

    return ProjectRecord(
        url=url,
        name=config.get("name", url),
        uuid=config_uuid,
        input_csv=Path(input_csv),
        sample_columns=sample_columns,
        display_columns=display_columns,
        column_labels=column_labels,
        output_columns=output_columns,
        column_types=column_types,
        theme=theme,
        layout=layout,
        users=users,
        users_by_uuid=users_by_uuid,
        user_id_by_secret=user_id_by_secret,
        secret_fp_by_user=secret_fp_by_user,
        workdir=project_workdir,
        render_cache_dir=render_cache_dir,
        config_path=config_path,
        secrets_path=secrets_path,
    )


class ProjectRegistry:
    def __init__(self, projects_dir: Path, workdir_root: Path):
        self.projects_dir = Path(projects_dir)
        self.workdir_root = Path(workdir_root)
        self._lock = threading.RLock()
        self._projects: dict[str, ProjectRecord] = {}
        self._projects_by_uuid: dict[uuid_mod.UUID, ProjectRecord] = {}
        self._mtimes: dict[str, tuple[float, float]] = {}
        self._warned_legacy: set[str] = set()
        self.last_reloaded_uuids: set[uuid_mod.UUID] = set()

    def refresh(self) -> bool:
        """Reloads projects whose config/secrets changed and unmounts the
        ones that no longer have both files. Returns True if anything
        changed (so the caller can decide whether it's worth, for example,
        purging derived caches like web/state.py's StateCache).

        `self.last_reloaded_uuids` is set to the uuids of every project that
        was actually (re)parsed on this call -- not just ones that were
        added/removed. A project whose dataset.* config changed (e.g. its
        output_columns) but whose uuid/users stayed the same still needs any
        cached AnnotationState for it purged, since sample_columns/
        output_columns are baked into that cached object at construction
        time (see web/auth.py, the only caller, which uses this to evict
        StateCache entries precisely)."""
        self.last_reloaded_uuids = set()
        if not self.projects_dir.is_dir():
            logger.warning("projects_dir doesn't exist: %s", self.projects_dir)
            return False

        pairs: dict[str, tuple[Path, Path]] = {}
        for entry in os.scandir(self.projects_dir):
            if not entry.is_file():
                continue
            if entry.name.endswith(CONFIG_SUFFIX):
                stem = entry.name[: -len(CONFIG_SUFFIX)]
                config_path, secrets_path = pairs.get(stem, (None, None))
                pairs[stem] = (Path(entry.path), secrets_path)
            elif entry.name.endswith(SECRETS_SUFFIX):
                stem = entry.name[: -len(SECRETS_SUFFIX)]
                config_path, secrets_path = pairs.get(stem, (None, None))
                pairs[stem] = (config_path, Path(entry.path))
            elif entry.name.endswith(LEGACY_CONFIG_SUFFIX) or entry.name.endswith(LEGACY_SECRETS_SUFFIX):
                if entry.name not in self._warned_legacy:
                    self._warned_legacy.add(entry.name)
                    logger.warning(
                        "found legacy YAML config %s, ignored -- recreate with annotator-init", entry.name
                    )

        new_mtimes: dict[str, tuple[float, float]] = {}
        stems_needing_reload = []
        for stem, (config_path, secrets_path) in pairs.items():
            if config_path is None or secrets_path is None:
                continue
            mtimes = (config_path.stat().st_mtime, secrets_path.stat().st_mtime)
            new_mtimes[stem] = mtimes
            if self._mtimes.get(stem) != mtimes:
                stems_needing_reload.append(stem)

        removed_stems = set(self._mtimes) - set(new_mtimes)

        if not stems_needing_reload and not removed_stems:
            return False

        loaded: dict[str, ProjectRecord] = {}
        for stem in stems_needing_reload:
            config_path, secrets_path = pairs[stem]
            try:
                loaded[stem] = load_project(config_path, secrets_path, self.workdir_root)
            except ProjectConfigError as exc:
                logger.error("project %r not mounted: %s", stem, exc)
            except Exception:
                logger.exception("unexpected error loading project %r", stem)

        with self._lock:
            for stem in removed_stems:
                old = self._projects.pop(stem, None)
                if old is not None:
                    self._projects_by_uuid.pop(old.uuid, None)
                self._mtimes.pop(stem, None)
            for stem, record in loaded.items():
                old = self._projects.get(stem)
                if old is not None and old.uuid != record.uuid:
                    self._projects_by_uuid.pop(old.uuid, None)
                self._projects[stem] = record
                self._projects_by_uuid[record.uuid] = record
                self._mtimes[stem] = new_mtimes[stem]
            # Stems that failed to load (ProjectConfigError) are left as
            # they were (serving the last good version) if they already
            # existed; if they never loaded, they simply don't appear in
            # self._projects.

        self.last_reloaded_uuids = {record.uuid for record in loaded.values()}
        return True

    def live_project_user_keys(self) -> set[tuple[uuid_mod.UUID, uuid_mod.UUID]]:
        """(project.uuid, user.uuid) for everything mounted right now.
        Used by StateCache to evict entries for projects/users that already
        disappeared from the config."""
        with self._lock:
            return {
                (project.uuid, user.uuid)
                for project in self._projects.values()
                for user in project.users.values()
            }

    def get_project(self, url_slug: str) -> ProjectRecord | None:
        with self._lock:
            return self._projects.get(url_slug)

    def get_project_by_uuid(self, project_uuid: uuid_mod.UUID) -> ProjectRecord | None:
        with self._lock:
            return self._projects_by_uuid.get(project_uuid)

    def all_projects(self) -> list[ProjectRecord]:
        with self._lock:
            return list(self._projects.values())
