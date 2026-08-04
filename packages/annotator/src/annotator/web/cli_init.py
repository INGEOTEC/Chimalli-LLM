"""CLI to create a new project: generates <url>.config.yaml +
<url>.secrets.yaml in --projects-dir, provisions each initial user's
workspace, and prints each one's magic link.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import yaml

from .registry import CONFIG_SUFFIX, SECRETS_SUFFIX, VALID_LAYOUTS, VALID_THEMES, load_project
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Creates a new annotation project.")
    parser.add_argument("--projects-dir", required=True, help="Directory where the .config.yaml/.secrets.yaml files live")
    parser.add_argument("--workdir-root", required=True, help="Root directory of the per-project/user workspaces")
    parser.add_argument("--name", required=True, help="Display name of the project")
    parser.add_argument("--url", required=True, help="Immutable slug of the project (used in the URL and to derive the uuid)")
    parser.add_argument("--input-csv", required=True, help="Input CSV to annotate")
    parser.add_argument("--labels", required=True, help="Comma-separated list of labels (max 10, mapped to 0-9)")
    parser.add_argument("--sample-columns", required=True, help="Comma-separated columns required in the input CSV")
    parser.add_argument("--display-columns", default=None, help="Columns to render as panels (default: --sample-columns)")
    parser.add_argument("--label-column", default="label")
    parser.add_argument("--label-datetime-column", default="label_datetime")
    parser.add_argument(
        "--user", action="append", default=[], type=_parse_user_arg, dest="users",
        help='Initial user: user_id:"Display Name". Repeatable.',
    )
    parser.add_argument("--admin", action="append", default=[], dest="admins", help="user_id with dashboard access. Repeatable.")
    parser.add_argument("--theme", default="dark-sidebar", choices=sorted(VALID_THEMES))
    parser.add_argument("--layout", default="stacked", choices=sorted(VALID_LAYOUTS))
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Only used to print the magic links")
    parser.add_argument("--force", action="store_true", help="Overwrites an existing project (regenerates every secret; invalidates old links)")
    args = parser.parse_args()

    if not args.users:
        parser.error("at least one --user is required")

    validate_slug(args.url, "--url")

    projects_dir = Path(args.projects_dir)
    projects_dir.mkdir(parents=True, exist_ok=True)
    workdir_root = Path(args.workdir_root)

    config_path = projects_dir / f"{args.url}{CONFIG_SUFFIX}"
    secrets_path = projects_dir / f"{args.url}{SECRETS_SUFFIX}"
    if (config_path.exists() or secrets_path.exists()) and not args.force:
        parser.error(
            f"a project with url={args.url!r} already exists in {projects_dir} "
            "(use --force to overwrite; this invalidates existing magic links)"
        )

    input_csv = Path(args.input_csv).resolve()
    if not input_csv.is_file():
        parser.error(f"--input-csv doesn't exist: {input_csv}")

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

    project_uuid = compute_project_uuid(args.url)

    known_user_ids = {user_id for user_id, _ in args.users}
    unknown_admins = set(args.admins) - known_user_ids
    if unknown_admins:
        parser.error(f"--admin references users not registered with --user: {sorted(unknown_admins)}")

    users_config = []
    secrets_map = {}
    for user_id, name in args.users:
        if not is_valid_slug(user_id):
            parser.error(f"invalid --user {user_id!r} (must be a slug: lowercase/digits/hyphen)")
        user_uuid = compute_user_uuid(project_uuid, user_id)
        secret = generate_secret()
        users_config.append({"name": name, "user": user_id, "uuid": str(user_uuid)})
        secrets_map[user_id] = secret

    config_doc = {
        "schema_version": 1,
        "name": args.name,
        "uuid": str(project_uuid),
        "url": args.url,
        "dataset": {
            "input_csv": str(input_csv),
            "sample_columns": sample_columns,
            "display_columns": display_columns,
            "label_column": args.label_column,
            "label_datetime_column": args.label_datetime_column,
            "labels": labels,
        },
        "ui": {"theme": args.theme, "layout": args.layout},
        "admins": args.admins,
        "users": users_config,
    }
    secrets_doc = {"schema_version": 1, "project_uuid": str(project_uuid), "secrets": secrets_map}

    with open(config_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(config_doc, fh, sort_keys=False)
    with open(secrets_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(secrets_doc, fh, sort_keys=False)
    secrets_path.chmod(0o600)
    config_path.chmod(0o644)

    project = load_project(config_path, secrets_path, workdir_root)
    for user in project.users.values():
        ensure_user_workspace(project, user)

    print(f"Project {args.url!r} created at {config_path} / {secrets_path}")
    print(f"Workspaces ready at {project.workdir}")
    print("Access links:")
    for user_id, secret in secrets_map.items():
        name = project.users[user_id].name
        link = build_magic_link(args.base_url, args.url, secret)
        print(f"  {name} ({user_id}): {link}")


if __name__ == "__main__":
    main()
