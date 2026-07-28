"""Combina varios CSV en formato unico en un solo archivo, para anotar todo junto.

Valida que todos los archivos de entrada tengan exactamente la cabecera del
formato unico y que no haya ids repetidos entre ellos (si los hubiera, el
error indica usar --source distinto al convertir cada archivo).

Ejemplo de uso:

    annotator-merge-csv \\
        --inputs gemma-3-1b.csv qwen-3.5-0.8b.csv mistral.csv vicuna.csv \\
        --output todo.csv
"""

from __future__ import annotations

import argparse
import csv
import sys

from .common import UNIFIED_FIELDS, write_unified_csv


def load_rows(path: str) -> list[dict]:
    with open(path, "rt", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != UNIFIED_FIELDS:
            raise SystemExit(
                f"{path}: la cabecera {reader.fieldnames} no coincide con el formato unico {UNIFIED_FIELDS}."
            )
        return list(reader)


def main() -> None:
    parser = argparse.ArgumentParser(description="Combina varios CSV de formato unico en uno solo.")
    parser.add_argument("--inputs", required=True, nargs="+", help="Rutas de los CSV de entrada")
    parser.add_argument("--output", required=True, help="Ruta del CSV combinado de salida")
    args = parser.parse_args()

    all_rows: list[dict] = []
    seen_ids: set[str] = set()
    for path in args.inputs:
        rows = load_rows(path)
        for row in rows:
            if row["id"] in seen_ids:
                raise SystemExit(
                    f"id duplicado entre archivos: {row['id']!r} (visto de nuevo en {path}). "
                    "Vuelve a convertir con un --source distinto para cada archivo de origen."
                )
            seen_ids.add(row["id"])
        all_rows.extend(rows)
        print(f"{path}: {len(rows)} filas", file=sys.stderr)

    count = write_unified_csv(args.output, all_rows)
    print(f"Escritas {count} filas combinadas en {args.output}")


if __name__ == "__main__":
    main()
