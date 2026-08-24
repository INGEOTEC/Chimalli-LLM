"""HTML sanitization with bleach. Everything injected as innerHTML in the
browser (kind: html, kind: markdown once converted, and the HTML built by
the csv_summary plugin) goes through here -- no exceptions, markdown/pandas
aren't safe on their own (they let raw HTML pass through)."""

from __future__ import annotations

import bleach
from bleach.css_sanitizer import CSSSanitizer

BASE_TAGS = [
    "p", "br", "b", "i", "em", "strong", "u", "code", "pre", "span", "div",
    "ul", "ol", "li", "blockquote", "h1", "h2", "h3", "h4", "a",
    "table", "thead", "tbody", "tr", "td", "th",
    "del", "ins", "mark", "audio", "source", "details", "summary"
]
BASE_ATTRS = {
    "a": ["href", "title", "target", "rel"],
    "audio": ["controls", "src", "preload"],
    "source": ["src", "type"],
    "mark": ["title", "style"],
    "*": ["class", "style", "title", "data-score", "data-label"],
}

# Without an explicit css_sanitizer, bleach.clean() strips every `style`
# attribute's *value* down to "" (it still keeps the empty attribute) rather
# than raising -- so token_highlight/context_highlight's inline
# background-color/--score-opacity silently rendered as no color at all.
# Keep this list to exactly what plugins actually emit inline.
_CSS_SANITIZER = CSSSanitizer(allowed_css_properties=["background-color", "--score-opacity"])


def sanitize_html(raw: str, extra_tags: list[str] | None = None) -> str:
    tags = BASE_TAGS + (extra_tags or [])
    cleaned = bleach.clean(
        raw, tags=tags, attributes=BASE_ATTRS, protocols=["http", "https", "mailto"],
        strip=True, css_sanitizer=_CSS_SANITIZER,
    )
    return bleach.linkify(cleaned, callbacks=[])

