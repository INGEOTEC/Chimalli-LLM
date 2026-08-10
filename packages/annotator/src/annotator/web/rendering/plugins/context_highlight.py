"""context_highlight plugin: highlights groups of target tokens/phrases in a text
and applies a fading color gradient to N neighboring tokens to the left and right.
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

DEFAULT_PALETTE = [
    "hsl(0, 85%, 60%)",      # Red
    "hsl(210, 85%, 55%)",    # Blue
    "hsl(135, 75%, 45%)",    # Green
    "hsl(280, 75%, 55%)",    # Purple
    "hsl(35, 90%, 55%)",     # Orange
    "hsl(180, 80%, 45%)",    # Cyan
]


def _parse_hex_or_hsl_to_rgb(color_str: str) -> tuple[int, int, int]:
    """Basic fallback converter for HEX colors to (r,g,b). Defaults to red if unparseable."""
    color_str = color_str.strip()
    if color_str.startswith("#"):
        hex_val = color_str.lstrip("#")
        if len(hex_val) == 3:
            hex_val = "".join(c * 2 for c in hex_val)
        if len(hex_val) == 6:
            try:
                r = int(hex_val[0:2], 16)
                g = int(hex_val[2:4], 16)
                b = int(hex_val[4:6], 16)
                return (r, g, b)
            except ValueError:
                pass
    return (239, 68, 68)  # default red-500


@register("context_highlight")
def render_context_highlight(ctx: RenderContext) -> ResolvedContent:
    val = (ctx.value or "").strip()
    if not val:
        return ResolvedContent(mime=OutputMime.TEXT, value="")

    text = ""
    groups_raw: list[Any] = []

    if val.startswith("{"):
        try:
            data = json.loads(val)
            text = str(data.get("text", ""))
            groups_raw = data.get("groups") or data.get("target_groups") or []
        except Exception:
            text = val
    else:
        text = val

    if not groups_raw:
        return ResolvedContent(mime=OutputMime.TEXT, value=text)

    # Configuration options
    window_size = int(ctx.options.get("window_size", 3))
    min_opacity = float(ctx.options.get("min_opacity", 0.15))
    window_size = max(1, window_size)

    # Standardize groups structure: list of {"tokens": [...], "color": "...", "label": "..."}
    parsed_groups = []
    for idx, g in enumerate(groups_raw):
        if isinstance(g, (list, tuple)):
            parsed_groups.append({
                "tokens": [str(t).lower() for t in g if t],
                "color": DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)],
                "label": f"Grupo {idx + 1}",
            })
        elif isinstance(g, dict):
            tokens = g.get("tokens") or g.get("keywords") or []
            if isinstance(tokens, str):
                tokens = [tokens]
            color = g.get("color") or DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
            label = g.get("label") or f"Grupo {idx + 1}"
            parsed_groups.append({
                "tokens": [str(t).lower() for t in tokens if t],
                "color": color,
                "label": label,
            })

    # Break text into tokens
    matches = list(_TOKEN_RE.finditer(text))
    if not matches:
        return ResolvedContent(mime=OutputMime.TEXT, value=text)

    # Extract word tokens for distance calculation
    word_indices = [i for i, m in enumerate(matches) if _WORD_RE.match(m.group())]

    # Map each word token index to its active group highlights
    # word_highlights[word_token_idx] = {group_idx: max_opacity}
    word_highlights: dict[int, dict[int, float]] = {i: {} for i in word_indices}

    lower_text = text.lower()

    for g_idx, group in enumerate(parsed_groups):
        for target_phrase in group["tokens"]:
            if not target_phrase:
                continue
            # Search all occurrences of target_phrase in text
            start_pos = 0
            while True:
                found_at = lower_text.find(target_phrase, start_pos)
                if found_at == -1:
                    break
                found_end = found_at + len(target_phrase)
                start_pos = found_at + 1

                # Identify word tokens overlapping with found range
                matched_word_indices = [
                    w_i for w_i in word_indices
                    if matches[w_i].start() < found_end and matches[w_i].end() > found_at
                ]
                if not matched_word_indices:
                    continue

                min_w = min(matched_word_indices)
                max_w = max(matched_word_indices)

                # Apply fading to range [min_w - window_size, max_w + window_size]
                first_w_pos = word_indices.index(min_w)
                last_w_pos = word_indices.index(max_w)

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

                    if dist == 0:
                        opacity = 1.0
                    else:
                        # Linear decay
                        opacity = 1.0 - (dist / (window_size + 1)) * (1.0 - min_opacity)
                        opacity = max(min_opacity, opacity)

                    current_max = word_highlights[real_w_idx].get(g_idx, 0.0)
                    if opacity > current_max:
                        word_highlights[real_w_idx][g_idx] = opacity

    # Build output HTML token by token
    html_parts = []
    for i, m in enumerate(matches):
        raw_piece = html.escape(m.group())
        if i in word_highlights and word_highlights[i]:
            # Pick highest opacity group
            best_g_idx, best_opacity = max(word_highlights[i].items(), key=lambda item: item[1])
            group_info = parsed_groups[best_g_idx]
            color = group_info["color"]
            label = html.escape(group_info["label"])

            r, g, b = _parse_hex_or_hsl_to_rgb(color)
            bg_style = f"background-color: rgba({r}, {g}, {b}, {best_opacity:.2f});"
            title_attr = f'{label} (intensidad: {int(best_opacity * 100)}%)'

            html_parts.append(
                f'<mark class="context-token" style="{bg_style}" title="{title_attr}">{raw_piece}</mark>'
            )
        else:
            html_parts.append(raw_piece)

    container_html = f'<div class="context-highlight-container">{"".join(html_parts)}</div>'
    return ResolvedContent(mime=OutputMime.HTML, value=sanitize_html(container_html))
