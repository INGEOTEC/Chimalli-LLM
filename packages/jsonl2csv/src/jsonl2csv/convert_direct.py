"""Converts the "direct" format to a unified CSV.

In this format each JSONL line already carries the full question, no need
to join it against a separate questions file:

    {"prompt_id": <template id>, "question_id": <question id>,
     "prompt": "<full question>", "respuesta": "<model response>",
     "LANG": "en"}

Note: there can be repeated question_ids with different responses (retries).
The output id is disambiguated automatically by appending a suffix
(-2, -3, ...).

Usage example:

    jsonl2csv-convert-direct \\
        --input INPUT.jsonl \\
        --output OUTPUT.csv \\
        --source SOURCE_NAME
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
        description="Converts an already-denormalized JSONL (question inline) to a unified CSV."
    )
    parser.add_argument("--input", required=True, help="Input JSONL file")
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
    rows = build_rows(args.input, source)
    rows = apply_limit_and_sample(rows, args.limit, args.sample, args.seed)
    count = write_unified_csv(args.output, rows)
    print(f"Wrote {count} rows to {args.output} (source={source!r})")


if __name__ == "__main__":
    main()
