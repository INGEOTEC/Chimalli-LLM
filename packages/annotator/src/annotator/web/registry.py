"""Project registry: loads/validates the config.toml + secrets.toml pair
inside each project's own subdirectory of --projects-dir, and exposes cheap
lookups by slug/uuid. A project's slug is always its subdirectory's name --
there's no separate "url" field to keep in sync with it.

`ProjectRegistry.refresh()` is called once at startup and every
REFRESH_INTERVAL_SECONDS thereafter by a background task (see
web/app.py's lifespan), not per-request: it does a cheap scandir of
--projects-dir and only re-parses the project directories whose mtime
changed since the last refresh. Swapping the live dict is atomic under a
short lock; TOML parsing/validation never happens inside the lock.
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

import markdown as markdown_lib
import tomlkit

from .outputs import OutputColumnConfig, OutputColumnError, OutputKind, parse_output_columns
from .rendering import HANDLER_REGISTRY
from .rendering.sanitize import sanitize_html
from .rendering.types import ColumnTypeConfig, HandlerKind, parse_column_types
from .uuids import compute_project_uuid, compute_user_uuid, is_valid_slug

logger = logging.getLogger("annotator.registry")

CONFIG_FILENAME = "config.toml"
SECRETS_FILENAME = "secrets.toml"
DATA_FILENAME = "data.csv"

# Old flat-file layouts (a project = two loose files directly in
# --projects-dir, named "<slug>.config.toml"/"<slug>.secrets.toml", or the
# even older YAML equivalents) are detected and ignored-with-a-warning, same
# treatment as the YAML->TOML migration -- never silently adopted.
_LEGACY_FILE_SUFFIXES = (".config.toml", ".secrets.toml", ".config.yaml", ".secrets.yaml")

VALID_THEMES = {"dark-sidebar", "dark", "light", "high-contrast", "solarized"}
VALID_LAYOUTS = {"stacked", "side-by-side", "sidebar-right"}
VALID_INSTRUCTIONS_POSITIONS = {"top", "bottom", "collapsible", "dropdown"}
DEFAULT_THEME = "dark-sidebar"
DEFAULT_LAYOUT = "stacked"
DEFAULT_INSTRUCTIONS_POSITION = "top"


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
    description: str | None = None
    description_html: str = ""
    instructions_position: str = DEFAULT_INSTRUCTIONS_POSITION
    sidebar_width: str | None = None
    group: str | None = None
    users_by_uuid: dict[uuid_mod.UUID, UserRecord] = field(repr=False, default_factory=dict)
    user_id_by_secret: dict[str, str] = field(repr=False, default_factory=dict)
    secret_fp_by_user: dict[str, str] = field(repr=False, default_factory=dict)
    workdir: Path = field(repr=False, default_factory=Path)
    render_cache_dir: Path = field(repr=False, default_factory=Path)
    config_path: Path = field(repr=False, default_factory=Path)
    secrets_path: Path = field(repr=False, default_factory=Path)

    def list_annotator_csvs(self) -> dict[str, Path]:
        return {u.user_id: u.data_csv for u in self.users.values()}


class ProjectConfigError(ValueError):
    """Invalid config/secrets -- the whole project doesn't get mounted."""


def _load_toml(path: Path) -> dict[str, Any]:
    with open(path, "rt", encoding="utf-8") as fh:
        data = tomlkit.parse(fh.read())
    return data


def load_project(project_dir: Path) -> ProjectRecord:
    """Loads and validates a project directory (config.toml + secrets.toml +
    data.csv + a users/ subdirectory for each annotator's private copy).
    Raises ProjectConfigError if the whole project must be rejected (invalid
    project uuid, secrets don't match, invalid slug). Individual users with
    an invalid uuid are dropped with a warning, they don't bring down the
    whole project.

    The project's slug is always `project_dir.name` -- there's no "url"
    field inside config.toml anymore (a leftover one is ignored with a
    warning, not an error, since it doesn't affect anything). Everything
    specific to this running project -- the dataset, each user's working
    copy, the render cache -- lives under this same `project_dir`; there's
    no separate --workdir-root tree anymore."""
    config_path = project_dir / CONFIG_FILENAME
    secrets_path = project_dir / SECRETS_FILENAME
    config = _load_toml(config_path)
    secrets_doc = _load_toml(secrets_path)

    url = project_dir.name
    if not is_valid_slug(url):
        raise ProjectConfigError(f"{project_dir}: invalid project directory name as slug: {url!r}")
    if config.get("url"):
        logger.warning(
            "%s: ignoring leftover 'url' field -- a project's slug is always its directory name (%r)",
            config_path, url,
        )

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
    input_csv = project_dir / DATA_FILENAME
    if not input_csv.is_file():
        raise ProjectConfigError(f"{project_dir}: missing {DATA_FILENAME}")
    sample_columns = list(dataset.get("sample_columns") or [])
    if not sample_columns:
        raise ProjectConfigError(f"{config_path}: dataset.sample_columns cannot be empty")
    display_columns = list(dataset.get("display_columns") or sample_columns)

    if "column_labels" in dataset or "column_types" in dataset:
        raise ProjectConfigError(
            f"{config_path}: dataset.column_labels/dataset.column_types are gone -- "
            "configure each column once under [dataset.column.<name>] instead "
            "(label/kind/plugin/options together), see the README's config.toml reference"
        )
    column_cfg_raw = dataset.get("column") or {}
    column_labels = {
        name: cfg["label"]
        for name, cfg in column_cfg_raw.items()
        if isinstance(cfg, dict) and cfg.get("label")
    }
    column_types = parse_column_types(column_cfg_raw)
    for col, cfg in column_types.items():
        name = cfg.plugin if cfg.kind is HandlerKind.PLUGIN else cfg.kind.value
        if name not in HANDLER_REGISTRY:
            raise ProjectConfigError(
                f"{config_path}: dataset.column.{col} references an unknown "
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
                    f"{col.source_column!r} must have dataset.column.{col.source_column}.kind = \"image\""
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

    sidebar_width_raw = ui.get("sidebar_width")
    sidebar_width = str(sidebar_width_raw) if sidebar_width_raw is not None else None

    group_raw = config.get("group")
    group = str(group_raw).strip() if group_raw is not None and str(group_raw).strip() else None

    description_raw = config.get("description") or config.get("instructions")
    if description_raw is None and isinstance(config.get("dataset"), dict):
        description_raw = config["dataset"].get("description") or config["dataset"].get("instructions")
    description = str(description_raw) if description_raw is not None else None
    if description:
        description_html = sanitize_html(markdown_lib.markdown(description, extensions=["fenced_code", "tables"]))
    else:
        description_html = ""

    instructions_pos_raw = (
        ui.get("instructions_position")
        or ui.get("description_position")
        or config.get("instructions_position")
        or config.get("description_position")
        or DEFAULT_INSTRUCTIONS_POSITION
    )
    if instructions_pos_raw not in VALID_INSTRUCTIONS_POSITIONS:
        logger.warning(
            "%s: unknown instructions_position (%r), using %r",
            config_path,
            instructions_pos_raw,
            DEFAULT_INSTRUCTIONS_POSITION,
        )
        instructions_pos_raw = DEFAULT_INSTRUCTIONS_POSITION
    if instructions_pos_raw == "dropdown":
        instructions_pos_raw = "collapsible"
    instructions_position = instructions_pos_raw

    admins_raw = set(config.get("admins") or [])

    project_workdir = project_dir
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
        input_csv=input_csv,
        sample_columns=sample_columns,
        display_columns=display_columns,
        column_labels=column_labels,
        output_columns=output_columns,
        column_types=column_types,
        theme=theme,
        layout=layout,
        users=users,
        description=description,
        description_html=description_html,
        instructions_position=instructions_position,
        sidebar_width=sidebar_width,
        group=group,
        users_by_uuid=users_by_uuid,
        user_id_by_secret=user_id_by_secret,
        secret_fp_by_user=secret_fp_by_user,
        workdir=project_workdir,
        render_cache_dir=render_cache_dir,
        config_path=config_path,
        secrets_path=secrets_path,
    )


class ProjectRegistry:
    def __init__(self, projects_dir: Path):
        self.projects_dir = Path(projects_dir)
        self._lock = threading.RLock()
        self._projects: dict[str, ProjectRecord] = {}
        self._projects_by_uuid: dict[uuid_mod.UUID, ProjectRecord] = {}
        self._mtimes: dict[str, tuple[float, float]] = {}
        self._warned_once: set[str] = set()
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
        time (see web/app.py's periodic refresh task, the only caller, which
        uses this to evict StateCache entries precisely)."""
        self.last_reloaded_uuids = set()
        if not self.projects_dir.is_dir():
            logger.warning("projects_dir doesn't exist: %s", self.projects_dir)
            return False

        project_dirs: dict[str, Path] = {}
        for entry in os.scandir(self.projects_dir):
            if entry.is_dir():
                project_dirs[entry.name] = Path(entry.path)
            elif entry.is_file() and entry.name.endswith(_LEGACY_FILE_SUFFIXES):
                if entry.name not in self._warned_once:
                    self._warned_once.add(entry.name)
                    logger.warning(
                        "found legacy flat-file project %s directly in --projects-dir, ignored -- "
                        "recreate with annotator-init (a project is now a subdirectory containing "
                        "%s/%s/%s)", entry.name, CONFIG_FILENAME, SECRETS_FILENAME, DATA_FILENAME,
                    )

        new_mtimes: dict[str, tuple[float, float]] = {}
        slugs_needing_reload = []
        for slug, project_dir in project_dirs.items():
            config_path = project_dir / CONFIG_FILENAME
            secrets_path = project_dir / SECRETS_FILENAME
            if not config_path.is_file() or not secrets_path.is_file():
                if slug not in self._warned_once:
                    self._warned_once.add(slug)
                    logger.warning("%s: missing %s/%s, ignored", project_dir, CONFIG_FILENAME, SECRETS_FILENAME)
                continue
            mtimes = (config_path.stat().st_mtime, secrets_path.stat().st_mtime)
            new_mtimes[slug] = mtimes
            if self._mtimes.get(slug) != mtimes:
                slugs_needing_reload.append(slug)

        removed_slugs = set(self._mtimes) - set(new_mtimes)

        if not slugs_needing_reload and not removed_slugs:
            return False

        loaded: dict[str, ProjectRecord] = {}
        for slug in slugs_needing_reload:
            try:
                loaded[slug] = load_project(project_dirs[slug])
            except ProjectConfigError as exc:
                logger.error("project %r not mounted: %s", slug, exc)
            except Exception:
                logger.exception("unexpected error loading project %r", slug)

        with self._lock:
            for slug in removed_slugs:
                old = self._projects.pop(slug, None)
                if old is not None:
                    self._projects_by_uuid.pop(old.uuid, None)
                self._mtimes.pop(slug, None)
            for slug, record in loaded.items():
                old = self._projects.get(slug)
                if old is not None and old.uuid != record.uuid:
                    self._projects_by_uuid.pop(old.uuid, None)
                self._projects[slug] = record
                self._projects_by_uuid[record.uuid] = record
                self._mtimes[slug] = new_mtimes[slug]
            # Slugs that failed to load (ProjectConfigError) are left as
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

    def projects_in_group(self, group: str) -> list[ProjectRecord]:
        with self._lock:
            return sorted(
                [p for p in self._projects.values() if p.group == group],
                key=lambda p: p.name.lower(),
            )

    def all_groups(self) -> list[str]:
        with self._lock:
            groups = {p.group for p in self._projects.values() if p.group}
            return sorted(groups, key=str.lower)

    def projects_by_group(self) -> dict[str | None, list[ProjectRecord]]:
        with self._lock:
            result: dict[str | None, list[ProjectRecord]] = {}
            for grp in self.all_groups():
                result[grp] = [p for p in self._projects.values() if p.group == grp]
                result[grp].sort(key=lambda p: p.name.lower())
            ungrouped = [p for p in self._projects.values() if not p.group]
            if ungrouped:
                ungrouped.sort(key=lambda p: p.name.lower())
                result[None] = ungrouped
            return result
