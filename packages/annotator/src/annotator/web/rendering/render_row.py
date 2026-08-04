"""Orquesta la resolucion de columnas: arma el RenderContext de cada columna
de display y despacha al HANDLER_REGISTRY. Usado por web/app.py tanto para
`GET /api/rows/{index}` (todas las columnas de una) como para el endpoint de
assets `GET /api/rows/{index}/render/{column}` (una sola, pidiendo el
ResolvedContent completo -- incluyendo source_path -- no solo su forma JSON).
"""

from __future__ import annotations

from pathlib import Path

from .registry import HANDLER_REGISTRY
from .types import ColumnTypeConfig, HandlerKind, OutputMime, RenderContext, ResolvedContent


def resolve_column(cfg: ColumnTypeConfig, ctx: RenderContext) -> ResolvedContent:
    name = cfg.plugin if cfg.kind is HandlerKind.PLUGIN else cfg.kind.value
    handler = HANDLER_REGISTRY.get(name)
    if handler is None:
        return ResolvedContent(mime=OutputMime.TEXT, value=f"[handler desconocido: {name}]", error="unknown_handler")
    try:
        return handler(ctx)
    except Exception as exc:
        # Un handler/plugin que falla nunca tumba el request completo.
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=str(exc))


def _make_context(
    row: dict, index: int, column: str, project_root: Path, cache_dir: Path, cfg: ColumnTypeConfig
) -> RenderContext:
    return RenderContext(
        column=column,
        value=row.get(column, ""),
        row=row,
        options=cfg.options,
        project_root=project_root,
        cache_dir=cache_dir,
        row_index=index,
    )


def render_column(
    row: dict,
    index: int,
    column: str,
    column_types: dict[str, ColumnTypeConfig],
    project_root: Path,
    cache_dir: Path,
) -> ResolvedContent:
    cfg = column_types.get(column) or ColumnTypeConfig(kind=HandlerKind.TEXT)
    ctx = _make_context(row, index, column, project_root, cache_dir, cfg)
    return resolve_column(cfg, ctx)


def render_row(
    row: dict,
    index: int,
    display_columns: list[str],
    column_types: dict[str, ColumnTypeConfig],
    project_root: Path,
    cache_dir: Path,
) -> dict:
    out = dict(row)
    rendered = {}
    for col in display_columns:
        cfg = column_types.get(col) or ColumnTypeConfig(kind=HandlerKind.TEXT)
        ctx = _make_context(row, index, col, project_root, cache_dir, cfg)
        rendered[col] = resolve_column(cfg, ctx).to_json()
    out["render"] = rendered
    return out
