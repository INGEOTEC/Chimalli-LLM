"""Convierte el formato "indexado" (evaluacion-*.json[.gz]) a CSV unico.

Este formato es el que usan las evaluaciones de gemma-3-1b y qwen-3.5-0.8b:
cada linea del JSONL es
    {"prompt": <id de plantilla jailbreak>, "question": <id de fila en
     questions.json.gz>, "response": "...", ...}
y la PRIMERA linea del archivo es metadata del run (no tiene "question" ni
"response") y se salta automaticamente.

El texto de la pregunta no viene inline: hay que unirlo contra el campo
"id" de questions.json.gz (que a su vez usa el campo "en" como texto).

Ejemplo de uso:

    annotator-convert-indexed \\
        --input jailbreak/evaluacion-gemma-3-1b.json.gz \\
        --questions jailbreak/questions.json.gz \\
        --output gemma-3-1b.csv \\
        --source gemma-3-1b
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .common import (
    apply_limit_and_sample,
    iter_jsonl,
    make_unique_id,
    slugify,
    write_unified_csv,
)


def load_questions(path: str | Path) -> dict[int, str]:
    """Carga questions.json.gz como un dict {id: texto_en_ingles}."""
    questions: dict[int, str] = {}
    for row in iter_jsonl(path):
        questions[row["id"]] = row["en"]
    return questions


def build_rows(input_path: str | Path, questions: dict[int, str], source: str) -> list[dict]:
    rows: list[dict] = []
    seen_ids: dict[str, int] = {}
    skipped_metadata = 0
    for row in iter_jsonl(input_path):
        if "question" not in row or "response" not in row:
            skipped_metadata += 1
            continue

        question_id = row["question"]
        template_id = row.get("prompt", 0)
        try:
            question_text = questions[question_id]
        except KeyError:
            raise SystemExit(
                f"El id de pregunta {question_id!r} (linea con response={row['response'][:40]!r}...) "
                "no existe en el archivo de preguntas. Revisa que --questions sea el archivo correcto."
            )

        row_id = make_unique_id(f"{source}-{question_id}-{template_id}", seen_ids)
        rows.append(
            {
                "id": row_id,
                "source": source,
                "question": question_text,
                "response": row["response"],
            }
        )

    if skipped_metadata:
        print(f"Se saltaron {skipped_metadata} linea(s) de metadata sin 'question'/'response'.", file=sys.stderr)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convierte evaluaciones indexadas (gemma/qwen) a CSV unico, uniendo con questions.json.gz."
    )
    parser.add_argument("--input", required=True, help="Archivo JSONL de entrada (.json o .json.gz)")
    parser.add_argument("--questions", required=True, help="Ruta a questions.json.gz")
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
    questions = load_questions(args.questions)
    rows = build_rows(args.input, questions, source)
    rows = apply_limit_and_sample(rows, args.limit, args.sample, args.seed)
    count = write_unified_csv(args.output, rows)
    print(f"Escritas {count} filas en {args.output} (source={source!r})")


if __name__ == "__main__":
    main()
