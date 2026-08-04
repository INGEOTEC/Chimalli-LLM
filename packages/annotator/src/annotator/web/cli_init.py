"""CLI para crear un proyecto nuevo: genera <url>.config.yaml +
<url>.secrets.yaml en --projects-dir, aprovisiona el workspace de cada
usuario inicial, e imprime el link magico de cada uno.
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
            f"--user debe tener el formato user_id:\"Nombre visible\", recibido: {raw!r}"
        )
    user_id, name = raw.split(":", 1)
    user_id = user_id.strip()
    name = name.strip()
    if not user_id or not name:
        raise argparse.ArgumentTypeError(f"--user invalido: {raw!r}")
    return user_id, name


def main() -> None:
    parser = argparse.ArgumentParser(description="Crea un proyecto nuevo de anotacion.")
    parser.add_argument("--projects-dir", required=True, help="Directorio donde viven los .config.yaml/.secrets.yaml")
    parser.add_argument("--workdir-root", required=True, help="Directorio raiz de los workspaces por proyecto/usuario")
    parser.add_argument("--name", required=True, help="Nombre visible del proyecto")
    parser.add_argument("--url", required=True, help="Slug inmutable del proyecto (usado en la URL y para derivar el uuid)")
    parser.add_argument("--input-csv", required=True, help="CSV de entrada a anotar")
    parser.add_argument("--labels", required=True, help="Lista de etiquetas separadas por coma (max 10, mapeadas a 0-9)")
    parser.add_argument("--sample-columns", required=True, help="Columnas requeridas en el CSV de entrada, separadas por coma")
    parser.add_argument("--display-columns", default=None, help="Columnas a renderizar como paneles (default: --sample-columns)")
    parser.add_argument("--label-column", default="label")
    parser.add_argument("--label-datetime-column", default="label_datetime")
    parser.add_argument(
        "--user", action="append", default=[], type=_parse_user_arg, dest="users",
        help='Usuario inicial: user_id:"Nombre visible". Repetible.',
    )
    parser.add_argument("--admin", action="append", default=[], dest="admins", help="user_id con acceso al dashboard. Repetible.")
    parser.add_argument("--theme", default="dark-sidebar", choices=sorted(VALID_THEMES))
    parser.add_argument("--layout", default="stacked", choices=sorted(VALID_LAYOUTS))
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Usado solo para imprimir los links magicos")
    parser.add_argument("--force", action="store_true", help="Sobrescribe un proyecto existente (regenera todos los secrets; invalida links viejos)")
    args = parser.parse_args()

    if not args.users:
        parser.error("se requiere al menos un --user")

    validate_slug(args.url, "--url")

    projects_dir = Path(args.projects_dir)
    projects_dir.mkdir(parents=True, exist_ok=True)
    workdir_root = Path(args.workdir_root)

    config_path = projects_dir / f"{args.url}{CONFIG_SUFFIX}"
    secrets_path = projects_dir / f"{args.url}{SECRETS_SUFFIX}"
    if (config_path.exists() or secrets_path.exists()) and not args.force:
        parser.error(
            f"ya existe un proyecto con url={args.url!r} en {projects_dir} "
            "(usa --force para sobrescribir; invalida los links magicos existentes)"
        )

    input_csv = Path(args.input_csv).resolve()
    if not input_csv.is_file():
        parser.error(f"--input-csv no existe: {input_csv}")

    sample_columns = [c.strip() for c in args.sample_columns.split(",") if c.strip()]
    display_columns = (
        [c.strip() for c in args.display_columns.split(",") if c.strip()]
        if args.display_columns
        else list(sample_columns)
    )
    labels = [l.strip() for l in args.labels.split(",") if l.strip()]
    if not labels or len(labels) > 10:
        parser.error("--labels debe tener entre 1 y 10 elementos")

    with open(input_csv, "rt", newline="", encoding="utf-8") as fh:
        header = set(csv.DictReader(fh).fieldnames or [])
    missing = set(sample_columns) - header
    if missing:
        parser.error(f"--input-csv no tiene las columnas {sorted(missing)}")

    project_uuid = compute_project_uuid(args.url)

    known_user_ids = {user_id for user_id, _ in args.users}
    unknown_admins = set(args.admins) - known_user_ids
    if unknown_admins:
        parser.error(f"--admin referencia usuarios no dados de alta con --user: {sorted(unknown_admins)}")

    users_config = []
    secrets_map = {}
    for user_id, name in args.users:
        if not is_valid_slug(user_id):
            parser.error(f"--user {user_id!r} invalido (debe ser un slug: minusculas/digitos/guion)")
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

    print(f"Proyecto {args.url!r} creado en {config_path} / {secrets_path}")
    print(f"Workspaces listos en {project.workdir}")
    print("Links de acceso:")
    for user_id, secret in secrets_map.items():
        name = project.users[user_id].name
        link = build_magic_link(args.base_url, args.url, secret)
        print(f"  {name} ({user_id}): {link}")


if __name__ == "__main__":
    main()
