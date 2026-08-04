"""Registro de proyectos: carga/valida los pares <slug>.config.yaml +
<slug>.secrets.yaml de --projects-dir, y expone lookups baratos por slug/uuid.

`ProjectRegistry.refresh()` se llama al principio de cada request (ver
web/auth.py); hace un scandir barato de --projects-dir y solo re-parsea los
pares cuyo mtime cambio desde el ultimo refresh. El swap del diccionario vivo
es atomico bajo un lock corto; el parseo/validacion YAML nunca ocurre dentro
del lock.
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

import yaml

from .rendering import HANDLER_REGISTRY
from .rendering.types import ColumnTypeConfig, HandlerKind, parse_column_types
from .uuids import compute_project_uuid, compute_user_uuid, is_valid_slug

logger = logging.getLogger("annotator.registry")

CONFIG_SUFFIX = ".config.yaml"
SECRETS_SUFFIX = ".secrets.yaml"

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
    label_column: str
    label_datetime_column: str
    labels: list[str]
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
    """Config/secrets invalidos -- el proyecto entero no se monta."""


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, "rt", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ProjectConfigError(f"{path}: el YAML raiz debe ser un mapeo")
    return data


def load_project(
    config_path: Path, secrets_path: Path, workdir_root: Path
) -> ProjectRecord:
    """Carga y valida un par config/secrets. Levanta ProjectConfigError si el
    proyecto entero debe rechazarse (uuid de proyecto invalido, secrets no
    corresponden, url/slugs invalidos). Usuarios individuales con uuid
    invalido se descartan con un warning, no tumban el proyecto completo.
    """
    config = _load_yaml(config_path)
    secrets_doc = _load_yaml(secrets_path)

    url = config.get("url")
    if not url or not is_valid_slug(url):
        raise ProjectConfigError(f"{config_path}: 'url' invalido o ausente: {url!r}")

    expected_project_uuid = compute_project_uuid(url)
    config_uuid_raw = config.get("uuid")
    try:
        config_uuid = uuid_mod.UUID(str(config_uuid_raw))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProjectConfigError(f"{config_path}: 'uuid' invalido: {config_uuid_raw!r}") from exc
    if config_uuid != expected_project_uuid:
        raise ProjectConfigError(
            f"{config_path}: uuid no coincide con uuid5(url={url!r}) esperado "
            f"({expected_project_uuid}); config corrupto o editado a mano."
        )

    secrets_project_uuid_raw = secrets_doc.get("project_uuid")
    try:
        secrets_project_uuid = uuid_mod.UUID(str(secrets_project_uuid_raw))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProjectConfigError(
            f"{secrets_path}: 'project_uuid' invalido: {secrets_project_uuid_raw!r}"
        ) from exc
    if secrets_project_uuid != expected_project_uuid:
        raise ProjectConfigError(
            f"{secrets_path}: project_uuid no coincide con el de {config_path}; "
            "es el secrets.yaml de otro proyecto?"
        )

    secrets_map = secrets_doc.get("secrets") or {}
    if not isinstance(secrets_map, dict):
        raise ProjectConfigError(f"{secrets_path}: 'secrets' debe ser un mapeo user -> token")

    dataset = config.get("dataset") or {}
    input_csv = dataset.get("input_csv")
    if not input_csv:
        raise ProjectConfigError(f"{config_path}: falta dataset.input_csv")
    sample_columns = list(dataset.get("sample_columns") or [])
    if not sample_columns:
        raise ProjectConfigError(f"{config_path}: dataset.sample_columns no puede estar vacio")
    display_columns = list(dataset.get("display_columns") or sample_columns)
    label_column = dataset.get("label_column", "label")
    label_datetime_column = dataset.get("label_datetime_column", "label_datetime")
    labels = list(dataset.get("labels") or [])
    if not labels or len(labels) > 10:
        raise ProjectConfigError(
            f"{config_path}: dataset.labels debe tener entre 1 y 10 elementos"
        )
    column_labels = dict(dataset.get("column_labels") or {})
    column_types = parse_column_types(dataset.get("column_types"))
    for col, cfg in column_types.items():
        name = cfg.plugin if cfg.kind is HandlerKind.PLUGIN else cfg.kind.value
        if name not in HANDLER_REGISTRY:
            raise ProjectConfigError(
                f"{config_path}: dataset.column_types.{col} referencia un handler "
                f"desconocido: {name!r}"
            )

    ui = config.get("ui") or {}
    theme = ui.get("theme", DEFAULT_THEME)
    if theme not in VALID_THEMES:
        logger.warning("%s: ui.theme desconocido (%r), usando %r", config_path, theme, DEFAULT_THEME)
        theme = DEFAULT_THEME
    layout = ui.get("layout", DEFAULT_LAYOUT)
    if layout not in VALID_LAYOUTS:
        logger.warning("%s: ui.layout desconocido (%r), usando %r", config_path, layout, DEFAULT_LAYOUT)
        layout = DEFAULT_LAYOUT

    admins_raw = set(config.get("admins") or [])

    project_workdir = workdir_root / url
    render_cache_dir = project_workdir / ".render_cache"

    raw_users = config.get("users") or []
    if not raw_users:
        raise ProjectConfigError(f"{config_path}: 'users' no puede estar vacio")

    users: dict[str, UserRecord] = {}
    users_by_uuid: dict[uuid_mod.UUID, UserRecord] = {}
    user_id_by_secret: dict[str, str] = {}
    secret_fp_by_user: dict[str, str] = {}

    for entry in raw_users:
        user_id = entry.get("user")
        name = entry.get("name") or user_id
        uuid_raw = entry.get("uuid")
        if not user_id or not is_valid_slug(user_id):
            logger.warning("%s: usuario con 'user' invalido, descartado: %r", config_path, user_id)
            continue
        expected_user_uuid = compute_user_uuid(expected_project_uuid, user_id)
        try:
            user_uuid = uuid_mod.UUID(str(uuid_raw))
        except (ValueError, TypeError, AttributeError):
            logger.warning(
                "%s: usuario %r con uuid invalido (%r), descartado", config_path, user_id, uuid_raw
            )
            continue
        if user_uuid != expected_user_uuid:
            logger.warning(
                "%s: usuario %r uuid no coincide con el esperado (%s != %s), descartado",
                config_path, user_id, user_uuid, expected_user_uuid,
            )
            continue
        secret = secrets_map.get(user_id)
        if not secret:
            logger.warning(
                "%s: usuario %r no tiene secret en %s, descartado", config_path, user_id, secrets_path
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
        raise ProjectConfigError(f"{config_path}: ningun usuario valido tras la validacion")

    unknown_admins = admins_raw - set(users)
    if unknown_admins:
        logger.warning("%s: admins desconocidos ignorados: %s", config_path, sorted(unknown_admins))

    return ProjectRecord(
        url=url,
        name=config.get("name", url),
        uuid=config_uuid,
        input_csv=Path(input_csv),
        sample_columns=sample_columns,
        display_columns=display_columns,
        column_labels=column_labels,
        label_column=label_column,
        label_datetime_column=label_datetime_column,
        labels=labels,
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

    def refresh(self) -> bool:
        """Recarga los proyectos cuyo config/secrets cambio y desmonta los
        que ya no tienen ambos archivos. Devuelve True si algo cambio (para
        que el caller decida si vale la pena, por ejemplo, purgar caches
        derivados como el StateCache de web/state.py)."""
        if not self.projects_dir.is_dir():
            logger.warning("projects_dir no existe: %s", self.projects_dir)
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
                logger.error("proyecto %r no se monta: %s", stem, exc)
            except Exception:
                logger.exception("error inesperado cargando proyecto %r", stem)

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
            # Los stems que fallaron al cargar (ProjectConfigError) se dejan
            # tal cual estaban (sirviendo la ultima version buena) si ya
            # existian; si nunca cargaron, simplemente no aparecen en
            # self._projects.

        return True

    def live_project_user_keys(self) -> set[tuple[uuid_mod.UUID, uuid_mod.UUID]]:
        """(project.uuid, user.uuid) de todo lo que esta montado ahora mismo.
        Usado por el StateCache para evictar entradas de proyectos/usuarios
        que ya desaparecieron del config."""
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
