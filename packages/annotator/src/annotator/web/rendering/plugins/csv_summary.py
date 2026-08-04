"""Plugin: takes a cell that references a CSV (path relative to the project)
and produces an HTML table with descriptive statistics + a row preview."""

from __future__ import annotations

import pandas as pd

from ..builtins import resolve_safe_path
from ..registry import register
from ..sanitize import TABLE_TAGS, sanitize_html
from ..types import OutputMime, RenderContext, ResolvedContent


@register("csv_summary")
def csv_summary(ctx: RenderContext) -> ResolvedContent:
    value = (ctx.value or "").strip()
    if not value:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="empty cell")
    try:
        path = resolve_safe_path(value, ctx.project_root)
    except ValueError as exc:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=str(exc))
    if not path.is_file():
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="csv not found")

    try:
        df = pd.read_csv(path)
    except Exception as exc:  # malformed csv, encoding, etc.
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=f"error reading csv: {exc}")

    preview_n = int(ctx.options.get("preview_rows", 10))
    describe_html = df.describe(include="all").to_html(classes="stats-table")
    preview_html = df.head(preview_n).to_html(classes="preview-table", index=False)
    html = (
        '<div class="csv-summary">'
        f"<h4>Summary</h4>{describe_html}"
        f"<h4>Preview (first {preview_n})</h4>{preview_html}"
        "</div>"
    )
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(html, extra_tags=TABLE_TAGS))
