"""Handlers built-in: text, markdown, html, image, json_pretty, link.

Registrados bajo el mismo HANDLER_REGISTRY que los plugins (ver registry.py);
`dataset.column_types[col].kind` referencia directamente el nombre con el que
se registran aca.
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
    """Resuelve `value` relativo a project_root y rechaza cualquier
    resultado que escape de ahi (path traversal). Esta es superficie de
    ataque genuinamente nueva: antes de esto ninguna celda de un CSV podia
    hacer que el servidor leyera un archivo arbitrario del filesystem."""
    root = project_root.resolve()
    candidate = (root / value).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError(f"path fuera del proyecto: {value!r}")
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
        return ResolvedContent(mime=OutputMime.TEXT, value=ctx.value, error=f"json invalido: {exc}")
    pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
    return ResolvedContent(mime=OutputMime.HTML, value=f"<pre>{html_module.escape(pretty)}</pre>")


@register("link")
def render_link(ctx: RenderContext) -> ResolvedContent:
    value = (ctx.value or "").strip()
    if not _URL_RE.match(value):
        return ResolvedContent(mime=OutputMime.TEXT, value=value, error="solo se aceptan URLs http(s)://")
    escaped = html_module.escape(value, quote=True)
    return ResolvedContent(
        mime=OutputMime.HTML,
        value=f'<a href="{escaped}" target="_blank" rel="noopener noreferrer">{escaped}</a>',
    )


@register("image")
def render_image(ctx: RenderContext) -> ResolvedContent:
    value = (ctx.value or "").strip()
    if not value:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="celda vacia")
    if _URL_RE.match(value):
        # URL externa: se referencia directo, no se proxea (evita SSRF de
        # que el servidor tenga que ir a buscar contenido arbitrario).
        return ResolvedContent(mime=OutputMime.PNG, asset_url=value)
    try:
        path = resolve_safe_path(value, ctx.project_root)
    except ValueError as exc:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=str(exc))
    if not path.is_file():
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="imagen no encontrada")
    return ResolvedContent(
        mime=OutputMime.PNG,
        asset_url=f"api/rows/{ctx.row_index}/render/{ctx.column}",
        source_path=path,
    )
