"""token_highlight plugin: highlights text spans with an opacity driven by a
score. Two ways to drive it:

1. `options.vocabulary` (static, defined once in config.toml): a list of
   `{"tokens": [...], "score": 0.0-1.0, "label": "..."}` entries -- the cell
   is then just plain text, scanned for whole-word matches of each entry's
   tokens. This is the simple, common case: a fixed lexicon of words that
   always carry the same importance (e.g. a sentiment/safety word list).
2. No `options.vocabulary`: the cell itself holds JSON
   `{"text": "...", "spans": [{"start": 0, "end": 5, "score": 0.8, "label": "unsafe"}]}`
   -- for genuinely per-row/dynamic scores (e.g. a model's per-token
   attention output), which a static TOML vocabulary can't express.

Anything more elaborate than "highlight some words with a score/color" --
conditional formatting, mixed structure, nested markup -- is better served
by pre-formatting the cell as `kind: html` yourself, or by a small dedicated
plugin (see README's "Writing a new plugin"), rather than stretching this
one to cover it.
"""

from __future__ import annotations

import html
import json
import re

from ..registry import register
from ..sanitize import sanitize_html
from ..types import OutputMime, RenderContext, ResolvedContent


def _parse_vocabulary(raw: list) -> list[dict]:
    parsed = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        raw_tokens = entry.get("tokens") or entry.get("keywords") or entry.get("patterns") or []
        if isinstance(raw_tokens, str):
            raw_tokens = [raw_tokens]
        is_regex = bool(entry.get("regex"))
        tokens = [str(t) for t in raw_tokens if t]
        if not is_regex:
            tokens = [t.lower() for t in tokens]  # regex patterns keep their case: lowering `\W` would break it
        parsed.append({
            "tokens": tokens,
            "regex": is_regex,
            "score": float(entry.get("score", 1.0)),
            "label": entry.get("label") or "",
        })
    return parsed


def _iter_vocabulary_matches(vocabulary: list[dict], text: str):
    """Yields (start, end, score, label) for every whole-word (or regex, if
    `regex: true`) match of any vocabulary entry in `text`."""
    lower_text = text.lower()
    for entry in vocabulary:
        if entry["regex"]:
            for pattern in entry["tokens"]:
                try:
                    compiled = re.compile(pattern, re.IGNORECASE | re.UNICODE)
                except re.error:
                    continue
                for m in compiled.finditer(text):
                    if m.end() > m.start():
                        yield m.start(), m.end(), entry["score"], entry["label"]
        else:
            for needle in entry["tokens"]:
                word_pattern = re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", re.UNICODE)
                for m in word_pattern.finditer(lower_text):
                    yield m.start(), m.end(), entry["score"], entry["label"]


def _resolve_vocabulary_spans(vocabulary: list[dict], text: str) -> list[dict]:
    """Turns vocabulary matches into the same span shape the JSON-cell mode
    uses, dropping any match that overlaps an earlier (lower-start) one --
    a static vocabulary can easily produce overlapping hits (e.g. "bank"
    inside a longer phrase also matched by another entry), and the rendering
    below assumes non-overlapping spans."""
    matches = sorted(_iter_vocabulary_matches(vocabulary, text), key=lambda m: m[0])
    spans = []
    last_end = -1
    for start, end, score, label in matches:
        if start < last_end:
            continue
        spans.append({"start": start, "end": end, "score": score, "label": label})
        last_end = end
    return spans


@register("token_highlight")
def render_token_highlight(ctx: RenderContext) -> ResolvedContent:
    vocabulary_raw = ctx.options.get("vocabulary")
    if vocabulary_raw:
        text = (ctx.value or "").strip()
        if not text:
            return ResolvedContent(mime=OutputMime.TEXT, value="")
        spans = _resolve_vocabulary_spans(_parse_vocabulary(vocabulary_raw), text)
    else:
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
