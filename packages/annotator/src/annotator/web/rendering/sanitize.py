"""Sanitizacion de HTML con bleach. Todo lo que se inyecta como innerHTML en
el navegador (kind: html, kind: markdown ya convertido, y el HTML que arma el
plugin csv_summary) pasa por aca -- sin excepciones, markdown/pandas no son
seguros por si solos (permiten HTML crudo pasar directo)."""

from __future__ import annotations

import bleach

BASE_TAGS = [
    "p", "br", "b", "i", "em", "strong", "u", "code", "pre", "span", "div",
    "ul", "ol", "li", "blockquote", "h1", "h2", "h3", "h4", "a",
]
BASE_ATTRS = {"a": ["href", "title", "target", "rel"], "*": ["class"]}
TABLE_TAGS = ["table", "thead", "tbody", "tr", "td", "th"]


def sanitize_html(raw: str, extra_tags: list[str] | None = None) -> str:
    tags = BASE_TAGS + (extra_tags or [])
    cleaned = bleach.clean(raw, tags=tags, attributes=BASE_ATTRS, protocols=["http", "https", "mailto"], strip=True)
    return bleach.linkify(cleaned, callbacks=[])
