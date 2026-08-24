"""CLI to retrieve or rotate the magic link of one or every user of an
existing project, without recreating it or needing the server to be
running. Shares its logic (build_magic_link/rotate_user_secret) with the
equivalent admin dashboard routes (web/app.py), so the CLI and the admin
dashboard leave secrets.toml in the same state.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .registry import CONFIG_FILENAME, SECRETS_FILENAME, load_project
from .secrets_mgmt import build_magic_link, get_user_secret, rotate_user_secret


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Shows or rotates the magic link of one or every user of a project."
    )
    parser.add_argument("--projects-dir", required=True)
    parser.add_argument("--url", required=True, help="Project slug")
    parser.add_argument("--user", default=None, help="Limit to this user_id (default: all)")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--rotate", action="store_true",
        help="Generates a new secret before printing the link; invalidates the previous link immediately.",
    )
    args = parser.parse_args()

    projects_dir = Path(args.projects_dir)
    project_dir = projects_dir / args.url
    if not (project_dir / CONFIG_FILENAME).is_file() or not (project_dir / SECRETS_FILENAME).is_file():
        parser.error(f"project {args.url!r} not found in {projects_dir}")

    project = load_project(project_dir)
    group_str = f" [group: {project.group}]" if project.group else ""
    print(f"Project: {project.name} ({args.url}){group_str}")

    if args.user is not None:
        if args.user not in project.users:
            parser.error(f"unknown user in project {args.url!r}: {args.user!r}")
        user_ids = [args.user]
    else:
        user_ids = list(project.users)

    for user_id in user_ids:
        if args.rotate:
            secret = rotate_user_secret(project, user_id)
            print(f"[rotated] {user_id!r}'s previous link stops working immediately.")
        else:
            secret = get_user_secret(project, user_id)
        name = project.users[user_id].name
        link = build_magic_link(args.base_url, args.url, secret)
        print(f"  {name} ({user_id}): {link}")


if __name__ == "__main__":
    main()
