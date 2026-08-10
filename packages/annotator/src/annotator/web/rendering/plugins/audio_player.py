"""audio_player plugin: renders an HTML5 audio player for audio files (.wav, .mp3, etc.)
or remote audio URLs.
"""

from __future__ import annotations

import html

from ..builtins import _URL_RE, resolve_safe_path
from ..registry import register
from ..sanitize import sanitize_html
from ..types import OutputMime, RenderContext, ResolvedContent


@register("audio_player")
def render_audio_player(ctx: RenderContext) -> ResolvedContent:
    value = (ctx.value or "").strip()
    if not value:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error="Fila de audio vacía")

    if _URL_RE.match(value):
        escaped_url = html.escape(value, quote=True)
        audio_html = f'<div class="audio-player-wrapper"><audio controls preload="metadata" src="{escaped_url}"></audio></div>'
        return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(audio_html))

    try:
        path = resolve_safe_path(value, ctx.project_root)
    except ValueError as exc:
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=str(exc))

    if not path.is_file():
        return ResolvedContent(mime=OutputMime.TEXT, value="", error=f"Archivo de audio no encontrado: {value}")

    asset_url = f"api/rows/{ctx.row_index}/render/{ctx.column}"
    audio_html = f'<div class="audio-player-wrapper"><audio controls preload="metadata" src="{asset_url}"></audio></div>'

    return ResolvedContent(
        mime=OutputMime.HTML,
        value=sanitize_html(audio_html),
        asset_url=asset_url,
        source_path=path,
    )
