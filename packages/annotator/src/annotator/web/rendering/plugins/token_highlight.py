"""token_highlight plugin: highlights text tokens/spans based on scores or safety categories
(e.g., {"text": "...", "spans": [{"start": 0, "end": 5, "score": 0.8, "label": "unsafe"}]}).
"""

from __future__ import annotations

import html
import json

from ..registry import register
from ..sanitize import sanitize_html
from ..types import OutputMime, RenderContext, ResolvedContent


@register("token_highlight")
def render_token_highlight(ctx: RenderContext) -> ResolvedContent:
    val = (ctx.value or "").strip()
    if not val:
        return ResolvedContent(mime=OutputMime.TEXT, value="")

    text = ""
    spans = []

    if val.startswith("{"):
        try:
            data = json.loads(val)
            text = str(data.get("text", ""))
            spans = data.get("spans") or data.get("highlights") or []
        except Exception:
            text = val
    else:
        text = val

    if not spans:
        return ResolvedContent(mime=OutputMime.TEXT, value=text)

    sorted_spans = sorted(spans, key=lambda s: s.get("start", 0))

    html_parts = []
    last_idx = 0

    for span in sorted_spans:
        start = span.get("start", 0)
        end = span.get("end", 0)
        score = span.get("score", 1.0)
        label = span.get("label", "")

        if start > last_idx:
            html_parts.append(html.escape(text[last_idx:start]))

        token_text = html.escape(text[start:end])
        opacity = min(1.0, max(0.2, float(score)))
        title_attr = html.escape(f"{label} ({score:.2f})" if label else f"Score: {score:.2f}")

        html_parts.append(
            f'<mark class="token-highlight" style="--score-opacity: {opacity};" title="{title_attr}">'
            f'{token_text}'
            f'</mark>'
        )
        last_idx = end

    if last_idx < len(text):
        html_parts.append(html.escape(text[last_idx:]))

    result_html = f'<div class="token-highlight-container">{"".join(html_parts)}</div>'
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(result_html))
