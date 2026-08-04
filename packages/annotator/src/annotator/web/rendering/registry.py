"""Single registry for rendering handlers: the same mechanism for the
built-ins (text/markdown/html/image/json_pretty/link) and for plugins
(csv_summary/matplotlib_plot/llm_summary/...). A handler is registered once
under a name; `dataset.column_types[col].kind` (built-in) or `.plugin`
(plugin) is that same name.
"""

from __future__ import annotations

from .types import Handler

HANDLER_REGISTRY: dict[str, Handler] = {}


def register(name: str):
    def deco(fn: Handler) -> Handler:
        if name in HANDLER_REGISTRY:
            raise ValueError(f"handler already registered: {name!r}")
        HANDLER_REGISTRY[name] = fn
        return fn

    return deco
