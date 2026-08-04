"""CLI para reobtener o rotar el link magico de uno o todos los usuarios de
un proyecto ya existente, sin necesidad de recrearlo ni de que el servidor
este corriendo. Comparte la logica (build_magic_link/rotate_user_secret) con
las rutas equivalentes del dashboard de administracion (web/app.py), para que
CLI y admin dejen el secrets.yaml en el mismo estado.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .registry import CONFIG_SUFFIX, SECRETS_SUFFIX, load_project
from .secrets_mgmt import build_magic_link, get_user_secret, rotate_user_secret


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Muestra o rota el link magico de uno o todos los usuarios de un proyecto."
    )
    parser.add_argument("--projects-dir", required=True)
    parser.add_argument("--workdir-root", required=True)
    parser.add_argument("--url", required=True, help="Slug del proyecto")
    parser.add_argument("--user", default=None, help="Limita a este user_id (default: todos)")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--rotate", action="store_true",
        help="Genera un secret nuevo antes de imprimir el link; invalida el link anterior de inmediato.",
    )
    args = parser.parse_args()

    projects_dir = Path(args.projects_dir)
    workdir_root = Path(args.workdir_root)
    config_path = projects_dir / f"{args.url}{CONFIG_SUFFIX}"
    secrets_path = projects_dir / f"{args.url}{SECRETS_SUFFIX}"
    if not config_path.exists() or not secrets_path.exists():
        parser.error(f"no se encontro el proyecto {args.url!r} en {projects_dir}")

    project = load_project(config_path, secrets_path, workdir_root)

    if args.user is not None:
        if args.user not in project.users:
            parser.error(f"usuario desconocido en el proyecto {args.url!r}: {args.user!r}")
        user_ids = [args.user]
    else:
        user_ids = list(project.users)

    for user_id in user_ids:
        if args.rotate:
            secret = rotate_user_secret(project, user_id)
            print(f"[rotado] el link anterior de {user_id!r} deja de funcionar de inmediato.")
        else:
            secret = get_user_secret(project, user_id)
        name = project.users[user_id].name
        link = build_magic_link(args.base_url, args.url, secret)
        print(f"  {name} ({user_id}): {link}")


if __name__ == "__main__":
    main()
