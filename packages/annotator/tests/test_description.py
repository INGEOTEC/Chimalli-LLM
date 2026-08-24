"""Unit tests for task description / annotation instructions in config and web rendering."""

from pathlib import Path
import tomlkit
import pytest

from annotator.web.registry import (
    load_project,
    DEFAULT_INSTRUCTIONS_POSITION,
    VALID_INSTRUCTIONS_POSITIONS,
)
from annotator.web.cli_init_edit import validate_draft_config
from annotator.web.uuids import compute_project_uuid, compute_user_uuid
from annotator.web.rendering.sanitize import sanitize_html


def _create_sample_project(project_dir: Path, description: str | None = None, instructions_position: str | None = None) -> None:
    project_dir.mkdir(parents=True, exist_ok=True)
    url = project_dir.name
    project_uuid = compute_project_uuid(url)
    user_uuid = compute_user_uuid(project_uuid, "test_user")

    data_csv = project_dir / "data.csv"
    data_csv.write_text("id,text,label\n1,sample text,\n", encoding="utf-8")

    config_dict = {
        "name": "Test Project",
        "uuid": str(project_uuid),
        "dataset": {
            "sample_columns": ["id", "text"],
            "display_columns": ["text"],
            "output_columns": [
                {
                    "name": "label",
                    "datetime_column": "label_datetime",
                    "kind": "single_select",
                    "choices": ["YES", "NO"],
                }
            ],
        },
        "ui": {"theme": "dark-sidebar", "layout": "stacked"},
        "admins": ["test_user"],
        "users": [{"user": "test_user", "name": "Test User", "uuid": str(user_uuid)}],
    }
    if description is not None:
        config_dict["description"] = description
    if instructions_position is not None:
        config_dict["ui"]["instructions_position"] = instructions_position

    config_path = project_dir / "config.toml"
    config_path.write_text(tomlkit.dumps(config_dict), encoding="utf-8")

    secrets_dict = {
        "schema_version": 1,
        "project_uuid": str(project_uuid),
        "secrets": {"test_user": "secret123"},
    }
    secrets_path = project_dir / "secrets.toml"
    secrets_path.write_text(tomlkit.dumps(secrets_dict), encoding="utf-8")


def test_load_project_with_markdown_description(tmp_path: Path):
    proj_dir = tmp_path / "my_project"
    desc_markdown = "### Guía\n- Punto 1\n- Punto 2\n\n**Importante**"
    _create_sample_project(proj_dir, description=desc_markdown, instructions_position="collapsible")

    project = load_project(proj_dir)
    assert project.description == desc_markdown
    assert project.instructions_position == "collapsible"
    assert "<h3>Guía</h3>" in project.description_html
    assert "<ul>" in project.description_html
    assert "<li>Punto 1</li>" in project.description_html
    assert "<strong>Importante</strong>" in project.description_html


def test_load_project_default_instructions_position(tmp_path: Path):
    proj_dir = tmp_path / "default_proj"
    _create_sample_project(proj_dir, description="Instrucciones simples")

    project = load_project(proj_dir)
    assert project.description == "Instrucciones simples"
    assert project.instructions_position == DEFAULT_INSTRUCTIONS_POSITION
    assert "<p>Instrucciones simples</p>" in project.description_html


def test_load_project_dropdown_alias(tmp_path: Path):
    proj_dir = tmp_path / "dropdown_proj"
    _create_sample_project(proj_dir, description="Dropdown task", instructions_position="dropdown")

    project = load_project(proj_dir)
    assert project.instructions_position == "collapsible"


def test_validate_draft_config_instructions_position():
    doc = tomlkit.document()
    doc["name"] = "My Project"
    doc["url"] = "my-proj"
    doc["dataset"] = {
        "sample_columns": ["text"],
        "output_columns": [{"name": "cat", "datetime_column": "cat_dt", "kind": "single_select", "choices": ["A", "B"]}],
    }
    doc["ui"] = {"theme": "light", "layout": "stacked", "instructions_position": "invalid_position"}
    doc["users"] = [{"user": "admin", "name": "Admin User"}]
    doc["admins"] = ["admin"]

    with pytest.raises(ValueError, match="ui.instructions_position must be one of"):
        validate_draft_config(doc)

    doc["ui"]["instructions_position"] = "collapsible"
    validate_draft_config(doc)


def test_sanitize_html_details_summary():
    raw_html = "<details><summary>Instrucciones</summary><p>Texto detallado</p></details>"
    cleaned = sanitize_html(raw_html)
    assert "<details>" in cleaned
    assert "<summary>Instrucciones</summary>" in cleaned
    assert "<p>Texto detallado</p>" in cleaned


def test_load_project_sidebar_width(tmp_path: Path):
    proj_dir = tmp_path / "width_proj"
    _create_sample_project(proj_dir)
    # Update config with sidebar_width
    config_path = proj_dir / "config.toml"
    doc = tomlkit.parse(config_path.read_text(encoding="utf-8"))
    doc["ui"]["sidebar_width"] = "380px"
    config_path.write_text(tomlkit.dumps(doc), encoding="utf-8")

    project = load_project(proj_dir)
    assert project.sidebar_width == "380px"
