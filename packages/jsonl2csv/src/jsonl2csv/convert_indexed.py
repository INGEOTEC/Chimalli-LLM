"""Converts the "indexed" format to a unified CSV.

In this format each JSONL line is
    {"prompt": <template/variant id>, "question": <row id in the
     questions file>, "response": "...", ...}
and the FIRST line of the file may be run metadata (has no "question" nor
"response") and is skipped automatically.

The question text isn't inline: it has to be joined against the "id" field
of the questions file (which in turn uses the "en" field as its text).

Usage example:

    jsonl2csv-convert-indexed \\
        --input INPUT.json.gz \\
        --questions QUESTIONS.json.gz \\
        --output OUTPUT.csv \\
        --source SOURCE_NAME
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
    """Loads the questions file as a dict {id: english_text}."""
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
                f"Question id {question_id!r} (line with response={row['response'][:40]!r}...) "
                "doesn't exist in the questions file. Check that --questions is the right file."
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
        print(f"Skipped {skipped_metadata} metadata line(s) without 'question'/'response'.", file=sys.stderr)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Converts an indexed-format JSONL to a unified CSV, joining against a questions file."
    )
    parser.add_argument("--input", required=True, help="Input JSONL file (.json or .json.gz)")
    parser.add_argument("--questions", required=True, help="Path to the questions file")
    parser.add_argument("--output", required=True, help="Path of the output unified CSV")
    parser.add_argument(
        "--source",
        default=None,
        help="Short name of the origin/model (the 'source' column). Inferred from --input's name if omitted.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Only use the first N rows")
    parser.add_argument("--sample", type=int, default=None, help="Take a random sample of N rows")
    parser.add_argument("--seed", type=int, default=0, help="Seed for --sample (default: 0)")
    args = parser.parse_args()

    source = args.source or slugify(args.input)
    questions = load_questions(args.questions)
    rows = build_rows(args.input, questions, source)
    rows = apply_limit_and_sample(rows, args.limit, args.sample, args.seed)
    count = write_unified_csv(args.output, rows)
    print(f"Wrote {count} rows to {args.output} (source={source!r})")


if __name__ == "__main__":
    main()
