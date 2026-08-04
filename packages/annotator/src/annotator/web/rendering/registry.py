"""Registro unico de handlers de renderizado: mismo mecanismo para los
builtins (text/markdown/html/image/json_pretty/link) y para los plugins
(csv_summary/matplotlib_plot/llm_summary/...). Un handler se registra una vez
bajo un nombre; `dataset.column_types[col].kind` (builtin) o `.plugin`
(plugin) es ese mismo nombre.
"""

from __future__ import annotations

from .types import Handler

HANDLER_REGISTRY: dict[str, Handler] = {}


def register(name: str):
    def deco(fn: Handler) -> Handler:
        if name in HANDLER_REGISTRY:
            raise ValueError(f"handler ya registrado: {name!r}")
        HANDLER_REGISTRY[name] = fn
        return fn

    return deco
