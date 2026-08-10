"""HTML sanitization with bleach. Everything injected as innerHTML in the
browser (kind: html, kind: markdown once converted, and the HTML built by
the csv_summary plugin) goes through here -- no exceptions, markdown/pandas
aren't safe on their own (they let raw HTML pass through)."""

from __future__ import annotations

import bleach

BASE_TAGS = [
    "p", "br", "b", "i", "em", "strong", "u", "code", "pre", "span", "div",
    "ul", "ol", "li", "blockquote", "h1", "h2", "h3", "h4", "a",
    "table", "thead", "tbody", "tr", "td", "th",
    "del", "ins", "mark", "audio", "source"
]
BASE_ATTRS = {
    "a": ["href", "title", "target", "rel"],
    "audio": ["controls", "src", "preload"],
    "source": ["src", "type"],
    "mark": ["title", "style"],
    "*": ["class", "style", "title", "data-score", "data-label"],
}


def sanitize_html(raw: str, extra_tags: list[str] | None = None) -> str:
    tags = BASE_TAGS + (extra_tags or [])
    cleaned = bleach.clean(raw, tags=tags, attributes=BASE_ATTRS, protocols=["http", "https", "mailto"], strip=True)
    return bleach.linkify(cleaned, callbacks=[])

