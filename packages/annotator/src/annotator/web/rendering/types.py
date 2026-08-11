"""Base types for the per-column rendering system: what to do (HandlerKind,
config-facing) vs. what was produced (OutputMime, output-facing). See
web/rendering/registry.py and web/rendering/builtins.py for the actual
resolution; this module only defines the data structures and the parsing of
each `[dataset.column.<name>]` entry's kind/plugin/options (label lives in
the same TOML table, but is read separately by web/registry.py -- this
module only cares about the rendering-relevant keys).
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
    """Parsed form of one dataset.column.<name> entry's kind/plugin/options."""

    kind: HandlerKind
    plugin: str | None = None
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderContext:
    """Everything a builtin/plugin needs to do its job."""

    column: str
    value: str
    row: dict[str, Any]
    options: dict[str, Any]
    project_root: Path
    cache_dir: Path
    row_index: int


@dataclass(frozen=True)
class ResolvedContent:
    """What a handler returns; the frontend renders based on `mime`.

    `source_path` is internal (never serialized to JSON for the client):
    the assets endpoint (`/api/rows/{index}/render/{column}`) uses it to
    know which file to serve, without exposing the filesystem path in the
    response that does travel to the browser (that one only carries
    `asset_url`).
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
    """Parses the kind/plugin/options keys out of each `dataset.column.<name>`
    entry (a `label` key may be present alongside them -- read separately by
    the caller, ignored here). Doesn't validate that a referenced `plugin:`
    exists in HANDLER_REGISTRY -- the caller does that (web/registry.py's
    load_project), once the plugin registry is already populated, to avoid a
    circular import between this module and registry.py/plugins/*.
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
                f"invalid dataset.column.{column}.kind: {kind_raw!r}"
            ) from exc
        plugin = spec.get("plugin")
        if kind is HandlerKind.PLUGIN and not plugin:
            raise ValueError(
                f"dataset.column.{column}: kind=plugin requires 'plugin:'"
            )
        options = spec.get("options") or {}
        if not isinstance(options, dict):
            raise ValueError(f"dataset.column.{column}.options must be a mapping")
        out[column] = ColumnTypeConfig(kind=kind, plugin=plugin, options=options)
    return out
