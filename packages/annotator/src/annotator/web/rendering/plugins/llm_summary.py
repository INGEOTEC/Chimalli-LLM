"""STUB plugin: summary/answer over a cell's content via an LLM.
Deliberately doesn't call any real backend -- `set_llm_backend()` is the
only seam a developer would need to touch to wire one up later; the rest of
the rendering pipeline doesn't change."""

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
            value="[llm_summary: no backend configured]",
            error="no_backend",
        )
    prompt = ctx.options.get("prompt", "Summarize the following:")
    text = _backend.complete(prompt=prompt, text=ctx.value or "")
    return ResolvedContent(mime=OutputMime.TEXT, value=text)
