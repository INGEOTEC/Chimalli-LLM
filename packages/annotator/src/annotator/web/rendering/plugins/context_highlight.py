"""context_highlight plugin: highlights groups of target words/patterns in a
text and fades a color gradient into the neighboring words on each side.
Overlapping groups at the same word are alpha-composited into a single
blended color instead of duplicating markup, so a collision is visibly
distinct from a single-group match. Only groups that actually matched
somewhere in this cell's text are listed in the color legend rendered below
the text -- this plugin only affects how a display column is rendered; it
has no logical link to any output column (a group's `label` may happen to
match a categorical output column's choice, purely as a naming convention
for the annotator, never as a wired-up connection).

Two ways to supply the groups:

1. `options.groups` (static, defined once in config.toml): the cell is then
   just plain text -- this is the common case, since the same fixed
   vocabulary/categories usually apply to every row in a column.
2. No `options.groups`: the cell itself holds JSON
   `{"text": "...", "groups": [...]}`, for the rarer case of genuinely
   per-row groups (e.g. entities extracted per-row by an upstream model).

Anything more elaborate than "highlight groups of words with a color" is
better served by pre-formatting the cell as `kind: html` yourself, or by a
small dedicated plugin (see README's "Writing a new plugin"), rather than
stretching this one to cover it.
"""

from __future__ import annotations

import html
import json
import re
from typing import Any

from ..registry import register
from ..sanitize import sanitize_html
from ..types import OutputMime, RenderContext, ResolvedContent

# Tokenize text into words and non-word sequences (preserving exact positions)
_TOKEN_RE = re.compile(r"\w+|[^\w\s]+|\s+", re.UNICODE)
_WORD_RE = re.compile(r"^\w+$", re.UNICODE)

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_HSL_RE = re.compile(r"^hsl\(\s*([\d.]+)\s*,\s*([\d.]+)%\s*,\s*([\d.]+)%\s*\)$", re.IGNORECASE)
_RGB_RE = re.compile(r"^rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$", re.IGNORECASE)

DEFAULT_PALETTE = [
    "hsl(0, 85%, 60%)",      # Red
    "hsl(210, 85%, 55%)",    # Blue
    "hsl(135, 75%, 45%)",    # Green
    "hsl(280, 75%, 55%)",    # Purple
    "hsl(35, 90%, 55%)",     # Orange
    "hsl(180, 80%, 45%)",    # Cyan
]

_FALLBACK_RGB = (239, 68, 68)  # red-500, used only if a color string is unparseable


def _hsl_to_rgb(h: float, s: float, l: float) -> tuple[int, int, int]:
    h = (h % 360) / 360.0
    s = max(0.0, min(1.0, s))
    l = max(0.0, min(1.0, l))
    if s == 0:
        r = g = b = l
    else:
        def hue_to_rgb(p: float, q: float, t: float) -> float:
            if t < 0:
                t += 1
            if t > 1:
                t -= 1
            if t < 1 / 6:
                return p + (q - p) * 6 * t
            if t < 1 / 2:
                return q
            if t < 2 / 3:
                return p + (q - p) * (2 / 3 - t) * 6
            return p

        q = l * (1 + s) if l < 0.5 else l + s - l * s
        p = 2 * l - q
        r = hue_to_rgb(p, q, h + 1 / 3)
        g = hue_to_rgb(p, q, h)
        b = hue_to_rgb(p, q, h - 1 / 3)
    return (round(r * 255), round(g * 255), round(b * 255))


def _parse_color_to_rgb(color_str: str) -> tuple[int, int, int]:
    color_str = color_str.strip()
    m = _HEX_RE.match(color_str)
    if m:
        hex_val = m.group(1)
        if len(hex_val) == 3:
            hex_val = "".join(c * 2 for c in hex_val)
        return (int(hex_val[0:2], 16), int(hex_val[2:4], 16), int(hex_val[4:6], 16))
    m = _HSL_RE.match(color_str)
    if m:
        return _hsl_to_rgb(float(m.group(1)), float(m.group(2)) / 100, float(m.group(3)) / 100)
    m = _RGB_RE.match(color_str)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return _FALLBACK_RGB


def _composite_over(layers: list[tuple[int, int, int, float]]) -> tuple[int, int, int, float]:
    """Collapses N semi-transparent (r,g,b,a) layers into a single one via
    the Porter-Duff 'over' operator, so an overlap renders as ONE mark with
    a blended color/alpha instead of stacking multiple elements on the same
    word (which is what "no se debe multiplicar" rules out)."""
    out_r = out_g = out_b = 0.0
    out_a = 0.0
    for r, g, b, a in layers:
        new_a = a + out_a * (1 - a)
        if new_a <= 0:
            continue
        out_r = (r * a + out_r * out_a * (1 - a)) / new_a
        out_g = (g * a + out_g * out_a * (1 - a)) / new_a
        out_b = (b * a + out_b * out_a * (1 - a)) / new_a
        out_a = new_a
    return (round(out_r), round(out_g), round(out_b), round(out_a, 3))


def _parse_groups(groups_raw: list[Any]) -> list[dict[str, Any]]:
    parsed = []
    for idx, g in enumerate(groups_raw):
        is_regex = False
        if isinstance(g, (list, tuple)):
            tokens = [str(t) for t in g if t]
            color = DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
            label = f"Grupo {idx + 1}"
        elif isinstance(g, dict):
            raw_tokens = g.get("tokens") or g.get("keywords") or g.get("patterns") or []
            if isinstance(raw_tokens, str):
                raw_tokens = [raw_tokens]
            is_regex = bool(g.get("regex"))
            tokens = [str(t) for t in raw_tokens if t]
            color = g.get("color") or DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
            label = g.get("label") or f"Grupo {idx + 1}"
        else:
            continue
        if not is_regex:
            tokens = [t.lower() for t in tokens]  # regex patterns keep their case: lowering `\W` would break it
        parsed.append({"tokens": tokens, "label": label, "regex": is_regex, "rgb": _parse_color_to_rgb(color)})
    return parsed


def _iter_group_matches(group: dict[str, Any], text: str):
    """Yields (start, end) character spans matched by this group's patterns.
    Literal tokens (the common case: a plain list of words) match whole
    words only -- `\\w` boundaries on both sides -- so "mal" doesn't light up
    inside "animal". `regex: true` opts a group into raw regex patterns for
    anything a literal word list can't express."""
    if group["regex"]:
        for pattern in group["tokens"]:
            try:
                compiled = re.compile(pattern, re.IGNORECASE | re.UNICODE)
            except re.error:
                continue
            for m in compiled.finditer(text):
                if m.end() > m.start():
                    yield m.start(), m.end()
    else:
        lower_text = text.lower()
        for needle in group["tokens"]:
            word_pattern = re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", re.UNICODE)
            for m in word_pattern.finditer(lower_text):
                yield m.start(), m.end()


@register("context_highlight")
def render_context_highlight(ctx: RenderContext) -> ResolvedContent:
    val = (ctx.value or "").strip()
    if not val:
        return ResolvedContent(mime=OutputMime.TEXT, value="")

    options_groups = ctx.options.get("groups")
    if options_groups:
        text = val
        groups_raw: list[Any] = options_groups
    else:
        text = ""
        groups_raw = []
        if val.startswith("{"):
            try:
                data = json.loads(val)
                text = str(data.get("text", ""))
                groups_raw = data.get("groups") or data.get("target_groups") or []
            except Exception:
                text = val
        else:
            text = val

    if not groups_raw or not text:
        return ResolvedContent(mime=OutputMime.TEXT, value=text)

    window_size = max(0, int(ctx.options.get("window_size", 3)))
    min_opacity = float(ctx.options.get("min_opacity", 0.15))

    parsed_groups = _parse_groups(groups_raw)
    if not parsed_groups:
        return ResolvedContent(mime=OutputMime.TEXT, value=text)

    matches = list(_TOKEN_RE.finditer(text))
    if not matches:
        return ResolvedContent(mime=OutputMime.TEXT, value=text)

    word_indices = [i for i, m in enumerate(matches) if _WORD_RE.match(m.group())]
    # word_highlights[word_token_idx] = {group_idx: opacity} -- every group active on that word
    word_highlights: dict[int, dict[int, float]] = {i: {} for i in word_indices}

    for g_idx, group in enumerate(parsed_groups):
        for start_pos, end_pos in _iter_group_matches(group, text):
            matched_word_indices = [
                w_i for w_i in word_indices if matches[w_i].start() < end_pos and matches[w_i].end() > start_pos
            ]
            if not matched_word_indices:
                continue
            first_w_pos = word_indices.index(min(matched_word_indices))
            last_w_pos = word_indices.index(max(matched_word_indices))
            left_bound = max(0, first_w_pos - window_size)
            right_bound = min(len(word_indices) - 1, last_w_pos + window_size)

            for w_pos in range(left_bound, right_bound + 1):
                real_w_idx = word_indices[w_pos]
                if w_pos < first_w_pos:
                    dist = first_w_pos - w_pos
                elif w_pos > last_w_pos:
                    dist = w_pos - last_w_pos
                else:
                    dist = 0
                opacity = 1.0 if dist == 0 else max(min_opacity, 1.0 - (dist / (window_size + 1)) * (1.0 - min_opacity))
                if opacity > word_highlights[real_w_idx].get(g_idx, 0.0):
                    word_highlights[real_w_idx][g_idx] = opacity

    used_group_indices = {g_idx for active in word_highlights.values() for g_idx in active}
    if not used_group_indices:
        return ResolvedContent(mime=OutputMime.TEXT, value=text)

    html_parts = []
    for i, m in enumerate(matches):
        raw_piece = html.escape(m.group())
        active = word_highlights.get(i) or {}
        if not active:
            html_parts.append(raw_piece)
            continue

        ordered = sorted(active.items())  # deterministic stacking order: group declaration order
        r, g, b, a = _composite_over([(*parsed_groups[g_idx]["rgb"], op) for g_idx, op in ordered])
        title = " + ".join(
            f"{parsed_groups[g_idx]['label']} ({int(op * 100)}%)"
            for g_idx, op in sorted(active.items(), key=lambda kv: -kv[1])
        )
        style = f"background-color: rgba({r}, {g}, {b}, {a});"
        html_parts.append(f'<mark class="context-token" style="{style}" title="{html.escape(title)}">{raw_piece}</mark>')

    legend_items = []
    for g_idx in sorted(used_group_indices):
        group = parsed_groups[g_idx]
        r, g, b = group["rgb"]
        legend_items.append(
            '<span class="context-legend-item">'
            f'<span class="context-legend-swatch" style="background-color: rgb({r}, {g}, {b});"></span>'
            f"{html.escape(group['label'])}"
            "</span>"
        )
    legend_html = f'<div class="context-highlight-legend">{"".join(legend_items)}</div>'

    container_html = f'<div class="context-highlight-container">{"".join(html_parts)}</div>{legend_html}'
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(container_html))
