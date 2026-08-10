"""diff_view plugin: compares two text/JSON fields (either two columns or a cell
holding a JSON object with 'a' and 'b' keys) and renders a styled HTML diff.
"""

from __future__ import annotations

import difflib
import html
import json

from ..registry import register
from ..sanitize import sanitize_html
from ..types import OutputMime, RenderContext, ResolvedContent


@register("diff_view")
def render_diff_view(ctx: RenderContext) -> ResolvedContent:
    other_column = ctx.options.get("other_column")
    text_a = ""
    text_b = ""

    if other_column:
        text_a = str(ctx.value or "")
        text_b = str(ctx.row.get(other_column, "") or "")
    else:
        val = (ctx.value or "").strip()
        if val.startswith("{"):
            try:
                data = json.loads(val)
                text_a = str(data.get("a") or data.get("left") or data.get("old") or "")
                text_b = str(data.get("b") or data.get("right") or data.get("new") or "")
            except Exception:
                text_a = val
        else:
            text_a = val

    label_a = html.escape(str(ctx.options.get("label_a", ctx.column)))
    label_b = html.escape(str(ctx.options.get("label_b", other_column or "Nuevo")))

    lines_a = text_a.splitlines(keepends=True)
    lines_b = text_b.splitlines(keepends=True)

    differ = difflib.HtmlDiff(wrapcolumn=60)
    table_html = differ.make_table(lines_a, lines_b, fromdesc=label_a, todesc=label_b, context=True)

    container_html = f'<div class="diff-view-wrapper">{table_html}</div>'
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(container_html))
