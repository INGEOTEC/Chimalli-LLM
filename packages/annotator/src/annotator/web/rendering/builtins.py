"""Built-in handlers: text, markdown, html, image, json_pretty, link.

Registered under the same HANDLER_REGISTRY as the plugins (see registry.py);
`dataset.column_types[col].kind` references directly the name they're
registered under here.
"""

from __future__ import annotations

import html as html_module
import json
import re
from pathlib import Path

import markdown as markdown_lib

from .registry import register
from .sanitize import sanitize_html
from .types import OutputMime, RenderContext, ResolvedContent

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def resolve_safe_path(value: str, project_root: Path) -> Path:
    """Resolves `value` relative to project_root and rejects any result
    that escapes it (path traversal). This is genuinely new attack surface:
    before this, no CSV cell could ever make the server read an arbitrary
    file from the filesystem."""
    root = project_root.resolve()
    candidate = (root / value).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError(f"path outside the project: {value!r}")
    return candidate


@register("text")
def render_text(ctx: RenderContext) -> ResolvedContent:
    return ResolvedContent(mime=OutputMime.TEXT, value=ctx.value or "")


@register("markdown")
def render_markdown(ctx: RenderContext) -> ResolvedContent:
    html_out = markdown_lib.markdown(ctx.value or "", extensions=["fenced_code", "tables"])
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(html_out))


@register("html")
def render_html(ctx: RenderContext) -> ResolvedContent:
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(ctx.value or ""))


@register("json_pretty")
def render_json_pretty(ctx: RenderContext) -> ResolvedContent:
    if not ctx.value:
        return ResolvedContent(mime=OutputMime.TEXT, value="")
    try:
        parsed = json.loads(ctx.value)
    except json.JSONDecodeError as exc:
        return ResolvedContent(mime=OutputMime.TEXT, value=ctx.value, error=f"invalid json: {exc}")
    pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
    return ResolvedContent(mime=OutputMime.HTML, value=f"<pre>{html_module.escape(pretty)}</pre>")


@register("link")
def render_link(ctx: RenderContext) -> ResolvedContent:
    value = (ctx.value or "").strip()
    if not _URL_RE.match(value):
        return ResolvedContent(mime=OutputMime.TEXT, value=value, error="only http(s):// URLs are accepted")
    escaped = html_module.escape(value, quote=True)
    return ResolvedContent(
        mime=OutputMime.HTML,
        value=f'<a href="{escaped}" target="_blank" rel="noopener noreferrer">{escaped}</a>',
    )


@register("image")
def render_image(ctx: RenderContext) -> ResolvedContent:
    value = (ctx.value or "").strip()
    if not value:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="empty cell")
    if _URL_RE.match(value):
        # External URL: referenced directly, not proxied (avoids SSRF from
        # having the server go fetch arbitrary content).
        return ResolvedContent(mime=OutputMime.PNG, asset_url=value)
    try:
        path = resolve_safe_path(value, ctx.project_root)
    except ValueError as exc:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=str(exc))
    if not path.is_file():
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="image not found")
    return ResolvedContent(
        mime=OutputMime.PNG,
        asset_url=f"api/rows/{ctx.row_index}/render/{ctx.column}",
        source_path=path,
    )
