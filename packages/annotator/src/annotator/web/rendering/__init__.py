"""Sistema de renderizado por columna: HandlerKind (config) -> handler ->
ResolvedContent (mime real de salida). Importar este paquete puebla
HANDLER_REGISTRY con los builtins y los plugins (efecto de import, mismo
patron que routers de FastAPI)."""

from . import builtins  # noqa: F401 -- registra los builtins por efecto de import
from . import plugins  # noqa: F401 -- registra los plugins por efecto de import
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
