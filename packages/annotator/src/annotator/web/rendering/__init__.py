"""Per-column rendering system: HandlerKind (config) -> handler ->
ResolvedContent (real output mime). Importing this package populates
HANDLER_REGISTRY with the built-ins and the plugins (import-time side
effect, same pattern as FastAPI routers)."""

from . import builtins  # noqa: F401 -- registers the built-ins as an import side effect
from . import plugins  # noqa: F401 -- registers the plugins as an import side effect
from .registry import HANDLER_REGISTRY, register
from .render_row import render_column, render_row, resolve_column
from .types import (
    ColumnTypeConfig,
    HandlerKind,
    OutputMime,
    RenderContext,
    ResolvedContent,
    parse_column_types,
)

__all__ = [
    "HANDLER_REGISTRY",
    "register",
    "render_column",
    "render_row",
    "resolve_column",
    "ColumnTypeConfig",
    "HandlerKind",
    "OutputMime",
    "RenderContext",
    "ResolvedContent",
    "parse_column_types",
]
