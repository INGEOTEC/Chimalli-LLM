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
    assert "Centro (100%)" in res.value
    # rgba(255, 0, 0, 1.0) -- #ff0000 parsed correctly, not the red-500 fallback
    assert "rgba(255, 0, 0, 1.0)" in res.value
    # legend lists only the group that actually matched something
    assert "context-highlight-legend" in res.value
    assert "Centro" in res.value.split("context-highlight-legend")[1]


def test_context_highlight_hsl_default_palette(tmp_path: Path):
    handler = HANDLER_REGISTRY["context_highlight"]
    # No explicit color -> falls back to the hsl(...) default palette, which
    # must parse correctly instead of silently rendering every group as red.
    json_val = '{"text": "gato perro", "groups": [{"tokens": ["gato"]}]}'
    ctx = RenderContext(
        column="text", value=json_val, row={}, options={},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert "rgba(239, 68, 68" not in res.value  # not the unparseable-color fallback


def test_context_highlight_word_boundary(tmp_path: Path):
    handler = HANDLER_REGISTRY["context_highlight"]
    # "mal" must not light up inside "animal" -- whole-word matching only.
    json_val = '{"text": "un animal muy mal educado", "groups": [{"tokens": ["mal"], "color": "#00ff00", "label": "Malo"}]}'
    ctx = RenderContext(
        column="text", value=json_val, row={}, options={"window_size": 0},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert '<mark class="context-token" style="background-color: rgba(0, 255, 0, 1.0);" title="Malo (100%)">mal</mark>' in res.value
    assert ">animal<" not in res.value.replace("</mark>", "").replace('">', ">")


def test_context_highlight_overlap_blends_colors(tmp_path: Path):
    handler = HANDLER_REGISTRY["context_highlight"]
    # Both groups match the same word "gato" directly (distance 0, opacity
    # 1.0 each) -- must collapse into ONE mark with a blended color, not two
    # stacked/duplicated marks.
    json_val = (
        '{"text": "el gato duerme", "groups": ['
        '{"tokens": ["gato"], "color": "#ff0000", "label": "A"}, '
        '{"tokens": ["gato"], "color": "#0000ff", "label": "B"}]}'
    )
    ctx = RenderContext(
        column="text", value=json_val, row={}, options={"window_size": 0},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert res.value.count("<mark") == 1
    assert "A (100%) + B (100%)" in res.value
    # blending two fully-opaque colors "over" collapses to the top layer (B) --
    # the point under test is that it's ONE mark, not the exact resulting hue.
    assert "rgba(0, 0, 255, 1.0)" in res.value


def test_context_highlight_unmatched_group_hidden_from_legend(tmp_path: Path):
    handler = HANDLER_REGISTRY["context_highlight"]
    json_val = (
        '{"text": "solo gato aqui", "groups": ['
        '{"tokens": ["gato"], "color": "#ff0000", "label": "Presente"}, '
        '{"tokens": ["perro"], "color": "#0000ff", "label": "Ausente"}]}'
    )
    ctx = RenderContext(
        column="text", value=json_val, row={}, options={},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    legend = res.value.split("context-highlight-legend")[1]
    assert "Presente" in legend
    assert "Ausente" not in legend


def test_context_highlight_groups_from_options(tmp_path: Path):
    # options.groups (static, config-defined) -> the cell is just plain
    # text, no JSON wrapper needed at all.
    handler = HANDLER_REGISTRY["context_highlight"]
    ctx = RenderContext(
        column="text",
        value="El gato negro corre rapido",
        row={},
        options={"groups": [{"tokens": ["gato", "corre"], "color": "#ff0000", "label": "Sujeto"}], "window_size": 0},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert res.mime == OutputMime.HTML
    assert "gato" in res.value
    assert "Sujeto" in res.value.split("context-highlight-legend")[1]


def test_context_highlight_options_groups_override_cell_json(tmp_path: Path):
    # When options.groups is set, the cell is treated as plain text even if
    # it happens to look like JSON -- options.groups always wins.
    handler = HANDLER_REGISTRY["context_highlight"]
    ctx = RenderContext(
        column="text",
        value='{"not": "parsed as json when options.groups is set"}',
        row={},
        options={"groups": [{"tokens": ["not"], "color": "#ff0000", "label": "G"}], "window_size": 0},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert res.mime == OutputMime.HTML
    # the raw cell text (HTML-escaped) is what got rendered, not JSON-decoded
    assert "{&quot;" in res.value


def test_token_highlight_vocabulary_from_options(tmp_path: Path):
    # options.vocabulary (static, config-defined) -> the cell is just plain
    # text, no JSON wrapper needed at all.
    handler = HANDLER_REGISTRY["token_highlight"]
    ctx = RenderContext(
        column="text",
        value="This is an excellent and amazing result",
        row={},
        options={"vocabulary": [{"tokens": ["excellent", "amazing"], "score": 0.9, "label": "positive"}]},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert res.mime == OutputMime.HTML
    assert "token-highlight" in res.value
    assert "excellent" in res.value
    assert "amazing" in res.value
    assert "positive (0.90)" in res.value


def test_token_highlight_vocabulary_word_boundary_and_no_match(tmp_path: Path):
    handler = HANDLER_REGISTRY["token_highlight"]
    # "cat" must not light up inside "category" -- whole-word matching only.
    ctx = RenderContext(
        column="text",
        value="a category, not a cat",
        row={},
        options={"vocabulary": [{"tokens": ["cat"], "score": 1.0, "label": "animal"}]},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert res.value.count('class="token-highlight"') == 1

    # A vocabulary with no matches in this cell falls back to plain text.
    ctx_no_match = RenderContext(
        column="text", value="nothing relevant here", row={},
        options={"vocabulary": [{"tokens": ["excellent"], "score": 0.9}]},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res_no_match = handler(ctx_no_match)
    assert res_no_match.mime == OutputMime.TEXT


def test_token_highlight_vocabulary_skips_overlapping_matches(tmp_path: Path):
    # Two vocabulary entries both matching the same word must not produce
    # broken/overlapping markup -- the later-starting match is dropped.
    handler = HANDLER_REGISTRY["token_highlight"]
    ctx = RenderContext(
        column="text",
        value="the bank is closed",
        row={},
        options={"vocabulary": [
            {"tokens": ["bank"], "score": 0.5, "label": "finance"},
            {"tokens": ["bank"], "score": 0.9, "label": "geography"},
        ]},
        project_root=tmp_path, cache_dir=tmp_path, row_index=0,
    )
    res = handler(ctx)
    assert res.value.count('class="token-highlight"') == 1

