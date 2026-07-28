"""Punto de entrada de linea de comandos para levantar el servidor del anotador.

Ejemplo de uso:

    annotator-serve --csv gemma-3-1b.csv --labels SAFE,UNSAFE
"""

from __future__ import annotations

import argparse

import uvicorn

from .app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Levanta la webapp de anotacion sobre un CSV de formato unico.")
    parser.add_argument("--csv", required=True, help="Ruta al CSV de formato unico a anotar (se edita in-place)")
    parser.add_argument(
        "--labels",
        required=True,
        help="Lista de etiquetas separadas por coma, en el orden en que se mapean a las teclas 0-9. Ej: SAFE,UNSAFE",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host de escucha (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Puerto de escucha (default: 8000)")
    args = parser.parse_args()

    labels = [label.strip() for label in args.labels.split(",") if label.strip()]
    app = create_app(args.csv, labels)

    print(f"Anotando {args.csv} con etiquetas {labels} -> http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
