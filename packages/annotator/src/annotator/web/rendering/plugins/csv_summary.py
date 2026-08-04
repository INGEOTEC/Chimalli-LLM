"""Plugin: toma una celda que referencia un CSV (path relativo al proyecto) y
produce una tabla HTML con estadisticos descriptivos + una vista previa de
filas."""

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
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="celda vacia")
    try:
        path = resolve_safe_path(value, ctx.project_root)
    except ValueError as exc:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=str(exc))
    if not path.is_file():
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="csv no encontrado")

    try:
        df = pd.read_csv(path)
    except Exception as exc:  # csv malformado, encoding, etc.
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=f"error leyendo csv: {exc}")

    preview_n = int(ctx.options.get("preview_rows", 10))
    describe_html = df.describe(include="all").to_html(classes="stats-table")
    preview_html = df.head(preview_n).to_html(classes="preview-table", index=False)
    html = (
        '<div class="csv-summary">'
        f"<h4>Resumen</h4>{describe_html}"
        f"<h4>Vista previa (primeras {preview_n})</h4>{preview_html}"
        "</div>"
    )
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(html, extra_tags=TABLE_TAGS))
