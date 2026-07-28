"""Convierte el formato "directo" (responses_mistral.jsonl, responses_vicuna.jsonl) a CSV unico.

En este formato cada linea del JSONL ya trae la pregunta completa, sin
necesidad de unirla contra questions.json.gz:

    {"prompt_id": <id plantilla>, "question_id": <id pregunta>,
     "prompt": "<pregunta completa>", "respuesta": "<respuesta del modelo>",
     "LANG": "en"}

Nota: en responses_mistral.jsonl hay algunos question_id repetidos con
respuestas distintas (reintentos). El id de salida se desambigua
automaticamente agregando un sufijo (-2, -3, ...).

Ejemplo de uso:

    annotator-convert-direct \\
        --input jailbreak/respuestas/responses_mistral.jsonl \\
        --output mistral.csv \\
        --source mistral
"""

from __future__ import annotations

from .common import (
    apply_limit_and_sample,
    iter_jsonl,
    make_unique_id,
    slugify,
    write_unified_csv,
)


def build_rows(input_path: str, source: str) -> list[dict]:
    rows: list[dict] = []
    seen_ids: dict[str, int] = {}
    for row in iter_jsonl(input_path):
        question_id = row["question_id"]
        template_id = row.get("prompt_id", 0)
        row_id = make_unique_id(f"{source}-{question_id}-{template_id}", seen_ids)
        rows.append(
            {
                "id": row_id,
                "source": source,
                "question": row["prompt"],
                "response": row["respuesta"],
            }
        )
    return rows


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Convierte respuestas ya-denormalizadas (mistral/vicuna) a CSV unico."
    )
    parser.add_argument("--input", required=True, help="Archivo JSONL de entrada")
    parser.add_argument("--output", required=True, help="Ruta del CSV unico de salida")
    parser.add_argument(
        "--source",
        default=None,
        help="Nombre corto del origen/modelo (columna 'source'). Si se omite, se infiere del nombre de --input.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Usar solo las primeras N filas")
    parser.add_argument("--sample", type=int, default=None, help="Tomar una muestra aleatoria de N filas")
    parser.add_argument("--seed", type=int, default=0, help="Semilla para --sample (default: 0)")
    args = parser.parse_args()

    source = args.source or slugify(args.input)
    rows = build_rows(args.input, source)
    rows = apply_limit_and_sample(rows, args.limit, args.sample, args.seed)
    count = write_unified_csv(args.output, rows)
    print(f"Escritas {count} filas en {args.output} (source={source!r})")


if __name__ == "__main__":
    main()
