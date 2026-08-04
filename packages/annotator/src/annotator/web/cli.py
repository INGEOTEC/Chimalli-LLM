"""Punto de entrada de linea de comandos para levantar el servidor del anotador.

Una sola instancia sirve todos los proyectos encontrados en --projects-dir
(ver `annotator-init` para crear uno). Ejemplo de uso:

    annotator-serve --projects-dir ./projects --workdir-root ./workdirs
"""

from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Levanta el servidor multi-proyecto del anotador (ver annotator-init para crear un proyecto)."
    )
    parser.add_argument(
        "--projects-dir", required=True,
        help="Directorio con los <slug>.config.yaml / <slug>.secrets.yaml de cada proyecto",
    )
    parser.add_argument(
        "--workdir-root", required=True,
        help="Directorio raiz de los workspaces (CSV privados) por proyecto/usuario",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host de escucha (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Puerto de escucha (default: 8000)")
    parser.add_argument(
        "--no-browser", action="store_true",
        help="No abrir automaticamente el navegador al iniciar el servidor",
    )
    parser.add_argument(
        "--cookie-secure", action="store_true",
        help="Marca la cookie de sesion como Secure (exige HTTPS). Usar solo detras de un reverse proxy TLS.",
    )
    args = parser.parse_args()

    app = create_app(args.projects_dir, args.workdir_root, cookie_secure=args.cookie_secure)

    url = f"http://{args.host}:{args.port}"
    print(f"Sirviendo proyectos de {args.projects_dir} -> {url}")
    print("Usa 'annotator-links --url <slug>' para obtener el link de cada usuario.")

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
