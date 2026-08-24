"""CLI to create a new project: generates <projects-dir>/<slug>/{config.toml,
secrets.toml,data.csv,users/}, provisions each initial user's workspace, and
prints each one's magic link. `--url` (the slug) is always required -- it's
what names the project's directory (and, in editor mode, the draft file) --
but it isn't stored inside config.toml itself.

Recommended default: run with just --projects-dir/--input-csv/--url (no
--name/--labels/--user/...). That opens a commented TOML template, in your
editor, showing every available option (all 5 output-column kinds, every
display column kind/plugin with a complete synthetic example) -- most
commented out, ready to uncomment and adapt -- instead of requiring a long
list of CLI flags to be memorized and typed correctly on one line. `--edit`
forces this mode explicitly; it's implied whenever no other content flag is
given. The file being edited is `<url>.config.toml.draft` in the directory
this command was run from, not a `/tmp` tempfile -- if something goes wrong
or editing is deferred, it's left there to resume with the same command
later (see web/cli_init_edit.py).

The flag-based mode (passing --name/--labels/--sample-columns/--user
explicitly) only creates a single `single_select` output column (named
"label"), covering the common single-category case -- kept for
scripted/non-interactive project creation (CI, bulk setup), where no one is
around to sit at an editor. Projects needing multiple output columns,
multi-select, numeric ranges, or bbox should use the editor flow, or
hand-edit the generated config.toml afterwards.
"""

from __future__ import annotations

import argparse
import csv
import shutil
from pathlib import Path
from typing import Any

import tomlkit

from .cli_init_edit import edit_until_valid, render_edit_template
from .registry import (
    CONFIG_FILENAME,
    DATA_FILENAME,
    SECRETS_FILENAME,
    VALID_INSTRUCTIONS_POSITIONS,
    VALID_LAYOUTS,
    VALID_THEMES,
    load_project,
)
from .secrets_mgmt import build_magic_link, generate_secret
from .uuids import compute_project_uuid, compute_user_uuid, is_valid_slug, validate_slug
from .workspace import ensure_user_workspace


def _parse_user_arg(raw: str) -> tuple[str, str]:
    if ":" not in raw:
        raise argparse.ArgumentTypeError(
            f'--user must have the format user_id:"Display Name", got: {raw!r}'
        )
    user_id, name = raw.split(":", 1)
    user_id = user_id.strip()
    name = name.strip()
    if not user_id or not name:
        raise argparse.ArgumentTypeError(f"invalid --user: {raw!r}")
    return user_id, name


def finalize_project(
    config_doc: dict[str, Any],
    input_csv: Path,
    projects_dir: Path,
    base_url: str,
    force: bool,
) -> None:
    """Given a fully-specified draft config (plain dict or a tomlkit
    TOMLDocument -- both support the Mapping access used here) and the
    source CSV to copy in, computes uuids, creates
    <projects_dir>/<url>/{config.toml,secrets.toml,data.csv}, provisions
    every user's workspace, and prints magic links. The one code path every
    annotator-init mode (flag-based and --edit) converges on.

    `url` is only ever used here to name the project directory and derive
    its uuid -- it's popped out and never written to config.toml, since a
    project's slug is always its directory name (see web/registry.py)."""
    url = config_doc.pop("url")
    validate_slug(url, "url")
    project_uuid = compute_project_uuid(url)

    project_dir = projects_dir / url
    if project_dir.exists() and not force:
        raise SystemExit(
            f"a project directory named {url!r} already exists in {projects_dir} "
            "(use --force to overwrite; this invalidates existing magic links)"
        )

    config_doc["uuid"] = str(project_uuid)

    secrets_map: dict[str, str] = {}
    for user_entry in config_doc["users"]:
        user_id = user_entry["user"]
        validate_slug(user_id, f"users[{user_id}].user")
        user_entry["uuid"] = str(compute_user_uuid(project_uuid, user_id))
        secrets_map[user_id] = generate_secret()

    secrets_doc = {"schema_version": 1, "project_uuid": str(project_uuid), "secrets": secrets_map}

    project_dir.mkdir(parents=True, exist_ok=True)
    config_path = project_dir / CONFIG_FILENAME
    secrets_path = project_dir / SECRETS_FILENAME
    shutil.copyfile(input_csv, project_dir / DATA_FILENAME)

    with open(config_path, "w", encoding="utf-8") as fh:
        fh.write(tomlkit.dumps(config_doc))
    with open(secrets_path, "w", encoding="utf-8") as fh:
        fh.write(tomlkit.dumps(secrets_doc))
    secrets_path.chmod(0o600)
    config_path.chmod(0o644)

    project = load_project(project_dir)
    for user in project.users.values():
        ensure_user_workspace(project, user)

    print(f"Project {url!r} created at {project_dir}")
    print(f"Workspaces ready at {project.workdir}")
    print("Access links:")
    for user_id, secret in secrets_map.items():
        name = project.users[user_id].name
        print(f"  {name} ({user_id}): {build_magic_link(base_url, url, secret)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Creates a new annotation project.")
    parser.add_argument("--projects-dir", required=True, help="Directory holding one subdirectory per project (config.toml/secrets.toml/data.csv/users/)")
    parser.add_argument(
        "--edit", action="store_true",
        help=(
            "Open a commented TOML template in your editor instead of specifying every flag "
            "below (default behavior already, when no other content flag is given)"
        ),
    )
    parser.add_argument("--name", help="Display name of the project")
    parser.add_argument(
        "--url", required=True,
        help="Immutable slug of the project: names its directory under --projects-dir and derives its uuid. Always required.",
    )
    parser.add_argument("--input-csv", required=True, help="Input CSV to annotate")
    parser.add_argument("--labels", help="Comma-separated list of labels (max 10, mapped to 0-9)")
    parser.add_argument("--sample-columns", help="Comma-separated columns required in the input CSV")
    parser.add_argument("--display-columns", default=None, help="Columns to render as panels (default: --sample-columns)")
    parser.add_argument("--label-column", default="label", help="CSV column name the single_select output column is saved to")
    parser.add_argument("--label-datetime-column", default=None, help="Default: <label-column>_datetime")
    parser.add_argument(
        "--user", action="append", default=[], type=_parse_user_arg, dest="users",
        help='Initial user: user_id:"Display Name". Repeatable.',
    )
    parser.add_argument("--admin", action="append", default=[], dest="admins", help="user_id with dashboard access. Repeatable.")
    parser.add_argument("--description", default=None, help="Description or instructions for the annotation task (supports Markdown)")
    parser.add_argument(
        "--instructions-position",
        default="top",
        choices=sorted(VALID_INSTRUCTIONS_POSITIONS),
        help="Position of the instructions panel in the web UI (top, bottom, collapsible; default: top)",
    )
    parser.add_argument("--group", default=None, help="Group name to organize related annotation projects")
    parser.add_argument("--theme", default="dark-sidebar", choices=sorted(VALID_THEMES))
    parser.add_argument("--layout", default="stacked", choices=sorted(VALID_LAYOUTS))
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Only used to print the magic links")
    parser.add_argument("--force", action="store_true", help="Overwrites an existing project (regenerates every secret; invalidates old links)")
    args = parser.parse_args()

    projects_dir = Path(args.projects_dir)
    projects_dir.mkdir(parents=True, exist_ok=True)

    validate_slug(args.url, "--url")

    input_csv = Path(args.input_csv).resolve()
    if not input_csv.is_file():
        parser.error(f"--input-csv doesn't exist: {input_csv}")

    # --url is always required now (it names the draft file below even in
    # editor mode), so it no longer counts as a "content flag" deciding
    # editor-vs-flags -- only the others do.
    content_flags = (
        args.name,
        args.group,
        args.description,
        args.labels,
        args.sample_columns,
        args.display_columns,
        args.users,
        args.admins,
    )
    any_content_flag = any(content_flags)

    if args.edit and any_content_flag:
        parser.error(
            "--edit is mutually exclusive with --name/--labels/--sample-columns/"
            "--display-columns/--user/--admin"
        )

    # No content flags at all -> open the editor by default, without requiring
    # an explicit --edit: this is the recommended way to create a project
    # (one file showing every option, vs. a long list of CLI flags to
    # memorize). The full flag set below still works for scripted/CI use.
    if args.edit or not any_content_flag:
        if not args.edit:
            print(
                "No --name/--labels/... flags given: opening the commented TOML "
                "template in your editor (the recommended way to create a project). "
                "Pass the full flag set instead for scripted/non-interactive creation."
            )
        draft_path = Path.cwd() / f"{args.url}.config.toml.draft"
        if draft_path.exists():
            print(f"Resuming draft at {draft_path}")
            template_text = draft_path.read_text(encoding="utf-8")
        else:
            with open(input_csv, "rt", newline="", encoding="utf-8") as fh:
                header = list(csv.DictReader(fh).fieldnames or [])
            template_text = render_edit_template(input_csv, args.url, header)
        config_doc = edit_until_valid(template_text, draft_path)
        finalize_project(config_doc, input_csv, projects_dir, args.base_url, args.force)
        draft_path.unlink(missing_ok=True)
        return

    if not args.name:
        parser.error("--name is required (or use --edit)")
    if not args.labels:
        parser.error("--labels is required (or use --edit)")
    if not args.sample_columns:
        parser.error("--sample-columns is required (or use --edit)")
    if not args.users:
        parser.error("at least one --user is required (or use --edit)")

    sample_columns = [c.strip() for c in args.sample_columns.split(",") if c.strip()]
    display_columns = (
        [c.strip() for c in args.display_columns.split(",") if c.strip()]
        if args.display_columns
        else list(sample_columns)
    )
    labels = [l.strip() for l in args.labels.split(",") if l.strip()]
    if not labels or len(labels) > 10:
        parser.error("--labels must have between 1 and 10 elements")

    with open(input_csv, "rt", newline="", encoding="utf-8") as fh:
        header = set(csv.DictReader(fh).fieldnames or [])
    missing = set(sample_columns) - header
    if missing:
        parser.error(f"--input-csv is missing columns {sorted(missing)}")

    known_user_ids = {user_id for user_id, _ in args.users}
    unknown_admins = set(args.admins) - known_user_ids
    if unknown_admins:
        parser.error(f"--admin references users not registered with --user: {sorted(unknown_admins)}")

    for user_id, _ in args.users:
        if not is_valid_slug(user_id):
            parser.error(f"invalid --user {user_id!r} (must be a slug: lowercase/digits/hyphen)")

    ui_config = {"theme": args.theme, "layout": args.layout}
    if args.instructions_position and args.instructions_position != "top":
        ui_config["instructions_position"] = "collapsible" if args.instructions_position == "dropdown" else args.instructions_position

    config_doc = {
        "schema_version": 1,
        "name": args.name,
        "url": args.url,
        "dataset": {
            "sample_columns": sample_columns,
            "display_columns": display_columns,
            "output_columns": [
                {
                    "name": args.label_column,
                    "datetime_column": datetime_column,
                    "kind": "single_select",
                    "choices": labels,
                }
            ],
        },
        "ui": ui_config,
        "admins": args.admins,
        "users": users_config,
    }
    if args.group:
        config_doc["group"] = args.group
    if args.description:
        config_doc["description"] = args.description

    finalize_project(config_doc, input_csv, projects_dir, args.base_url, args.force)


if __name__ == "__main__":
    main()
