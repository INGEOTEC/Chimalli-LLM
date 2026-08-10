"""Unit tests for built-in and extended rendering plugins."""

from pathlib import Path
from annotator.web.rendering.registry import HANDLER_REGISTRY
from annotator.web.rendering.types import OutputMime, RenderContext
import pytest


def test_registered_plugins():
    assert "diff_view" in HANDLER_REGISTRY
    assert "audio_player" in HANDLER_REGISTRY
    assert "token_highlight" in HANDLER_REGISTRY
    assert "context_highlight" in HANDLER_REGISTRY


def test_diff_view_plugin(tmp_path: Path):
    handler = HANDLER_REGISTRY["diff_view"]
    ctx = RenderContext(
        column="response",
        value="Hola mundo",
        row={"response": "Hola mundo", "other": "Hola universo"},
        options={"other_column": "other"},
        project_root=tmp_path,
        cache_dir=tmp_path,
        row_index=0,
    )
    res = handler(ctx)
    assert res.mime == OutputMime.HTML
    assert "diff-view-wrapper" in res.value
    assert "table" in res.value


def test_audio_player_plugin(tmp_path: Path):
    handler = HANDLER_REGISTRY["audio_player"]
    # Remote URL
    ctx_url = RenderContext(
        column="audio",
        value="https://example.com/sound.mp3",
        row={},
        options={},
        project_root=tmp_path,
        cache_dir=tmp_path,
        row_index=0,
    )
    res_url = handler(ctx_url)
    assert res_url.mime == OutputMime.HTML
    assert "<audio" in res_url.value
    assert "https://example.com/sound.mp3" in res_url.value


def test_token_highlight_plugin(tmp_path: Path):
    handler = HANDLER_REGISTRY["token_highlight"]
    json_val = '{"text": "El perro corre rápido", "spans": [{"start": 3, "end": 8, "score": 0.9, "label": "animal"}]}'
    ctx = RenderContext(
        column="text",
        value=json_val,
        row={},
        options={},
        project_root=tmp_path,
        cache_dir=tmp_path,
        row_index=0,
    )
    res = handler(ctx)
    assert res.mime == OutputMime.HTML
    assert "token-highlight" in res.value
    assert "perro" in res.value
    assert "animal" in res.value


def test_context_highlight_plugin(tmp_path: Path):
    handler = HANDLER_REGISTRY["context_highlight"]
    json_val = '{"text": "Uno dos tres cuatro cinco seis siete", "groups": [{"tokens": ["cuatro"], "color": "#ff0000", "label": "Centro"}]}'
    ctx = RenderContext(
        column="text",
        value=json_val,
        row={},
        options={"window_size": 2},
        project_root=tmp_path,
        cache_dir=tmp_path,
        row_index=0,
    )
    res = handler(ctx)
    assert res.mime == OutputMime.HTML
    assert "context-highlight-container" in res.value
    assert "context-token" in res.value
    assert "cuatro" in res.value
    assert "Centro (intensidad: 100%)" in res.value

