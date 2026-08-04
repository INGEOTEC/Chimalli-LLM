"""Plugin STUB: resumen/respuesta sobre el contenido de una celda via un
LLM. Deliberadamente no llama a ningun backend real -- `set_llm_backend()` es
el unico seam que un desarrollador necesitaria tocar para conectar uno mas
adelante; el resto del pipeline de renderizado no cambia."""

from __future__ import annotations

from typing import Protocol

from ..registry import register
from ..types import OutputMime, RenderContext, ResolvedContent


class LLMBackend(Protocol):
    def complete(self, prompt: str, text: str) -> str: ...


_backend: LLMBackend | None = None


def set_llm_backend(backend: LLMBackend | None) -> None:
    global _backend
    _backend = backend


@register("llm_summary")
def llm_summary(ctx: RenderContext) -> ResolvedContent:
    if _backend is None:
        return ResolvedContent(
            mime=OutputMime.TEXT,
            value="[llm_summary: no hay backend configurado]",
            error="no_backend",
        )
    prompt = ctx.options.get("prompt", "Resume lo siguiente:")
    text = _backend.complete(prompt=prompt, text=ctx.value or "")
    return ResolvedContent(mime=OutputMime.TEXT, value=text)
