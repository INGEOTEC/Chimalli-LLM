"""Orchestrates column resolution: builds the RenderContext for each display
column and dispatches to HANDLER_REGISTRY. Used by web/app.py both for
`GET /api/rows/{index}` (every column at once) and for the assets endpoint
`GET /api/rows/{index}/render/{column}` (a single one, requesting the full
ResolvedContent -- including source_path -- not just its JSON form).
"""

from __future__ import annotations

from pathlib import Path

from .registry import HANDLER_REGISTRY
from .types import ColumnTypeConfig, HandlerKind, OutputMime, RenderContext, ResolvedContent


def resolve_column(cfg: ColumnTypeConfig, ctx: RenderContext) -> ResolvedContent:
    name = cfg.plugin if cfg.kind is HandlerKind.PLUGIN else cfg.kind.value
    handler = HANDLER_REGISTRY.get(name)
    if handler is None:
        return ResolvedContent(mime=OutputMime.TEXT, value=f"[unknown handler: {name}]", error="unknown_handler")
    try:
        return handler(ctx)
    except Exception as exc:
        # A failing handler/plugin never brings down the whole request.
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
