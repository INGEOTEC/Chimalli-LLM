"""Tipos base del sistema de renderizado por columna: que hacer (HandlerKind,
config-facing) vs. que se produjo (OutputMime, output-facing). Ver
web/rendering/registry.py y web/rendering/builtins.py para la resolucion real;
este modulo solo define las estructuras de datos y el parseo de
`dataset.column_types` del config.yaml.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class HandlerKind(str, Enum):
    TEXT = "text"
    MARKDOWN = "markdown"
    HTML = "html"
    IMAGE = "image"
    JSON_PRETTY = "json_pretty"
    LINK = "link"
    PLUGIN = "plugin"


class OutputMime(str, Enum):
    TEXT = "text/plain"
    HTML = "text/html"
    PNG = "image/png"


@dataclass(frozen=True)
class ColumnTypeConfig:
    """Forma parseada de una entrada de dataset.column_types."""

    kind: HandlerKind
    plugin: str | None = None
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderContext:
    """Todo lo que un builtin/plugin necesita para hacer su trabajo."""

    column: str
    value: str
    row: dict[str, Any]
    options: dict[str, Any]
    project_root: Path
    cache_dir: Path
    row_index: int


@dataclass(frozen=True)
class ResolvedContent:
    """Lo que devuelve un handler; el frontend renderiza segun `mime`.

    `source_path` es interno (nunca se serializa a JSON hacia el cliente):
    el endpoint de assets (`/api/rows/{index}/render/{column}`) lo usa para
    saber que archivo servir, sin exponer la ruta del filesystem en la
    respuesta que si viaja al navegador (esa lleva solo `asset_url`).
    """

    mime: OutputMime
    value: str | None = None
    asset_url: str | None = None
    error: str | None = None
    source_path: Path | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"mime": self.mime.value}
        if self.value is not None:
            out["value"] = self.value
        if self.asset_url is not None:
            out["asset_url"] = self.asset_url
        if self.error is not None:
            out["error"] = self.error
        return out


Handler = Callable[[RenderContext], ResolvedContent]


DEFAULT_COLUMN_TYPE = ColumnTypeConfig(kind=HandlerKind.TEXT)


def parse_column_types(raw: dict[str, Any] | None) -> dict[str, ColumnTypeConfig]:
    """Parsea dataset.column_types. No valida que el `plugin:` referenciado
    exista en el HANDLER_REGISTRY -- eso lo hace el caller (create_app), una
    vez que el registro de plugins ya esta poblado, para no crear un import
    circular entre este modulo y registry.py/plugins/*.
    """
    raw = raw or {}
    out: dict[str, ColumnTypeConfig] = {}
    for column, spec in raw.items():
        spec = spec or {}
        kind_raw = spec.get("kind", "text")
        try:
            kind = HandlerKind(kind_raw)
        except ValueError as exc:
            raise ValueError(
                f"dataset.column_types.{column}.kind invalido: {kind_raw!r}"
            ) from exc
        plugin = spec.get("plugin")
        if kind is HandlerKind.PLUGIN and not plugin:
            raise ValueError(
                f"dataset.column_types.{column}: kind=plugin requiere 'plugin:'"
            )
        options = spec.get("options") or {}
        if not isinstance(options, dict):
            raise ValueError(f"dataset.column_types.{column}.options debe ser un mapeo")
        out[column] = ColumnTypeConfig(kind=kind, plugin=plugin, options=options)
    return out
