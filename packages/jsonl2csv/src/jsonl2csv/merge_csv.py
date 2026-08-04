"""Merges several unified-format CSVs into a single file, to annotate them together.

Validates that every input file has exactly the unified format's header and
that there are no duplicate ids between them (if there are, the error tells
you to use a different --source when converting each file).

Usage example:

    jsonl2csv-merge-csv \\
        --inputs SOURCE_A.csv SOURCE_B.csv SOURCE_C.csv \\
        --output OUTPUT.csv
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
                f"{path}: header {reader.fieldnames} doesn't match the unified format {UNIFIED_FIELDS}."
            )
        return list(reader)


def main() -> None:
    parser = argparse.ArgumentParser(description="Merges several unified-format CSVs into one.")
    parser.add_argument("--inputs", required=True, nargs="+", help="Paths of the input CSVs")
    parser.add_argument("--output", required=True, help="Path of the combined output CSV")
    args = parser.parse_args()

    all_rows: list[dict] = []
    seen_ids: set[str] = set()
    for path in args.inputs:
        rows = load_rows(path)
        for row in rows:
            if row["id"] in seen_ids:
                raise SystemExit(
                    f"duplicate id across files: {row['id']!r} (seen again in {path}). "
                    "Convert again with a different --source for each source file."
                )
            seen_ids.add(row["id"])
        all_rows.extend(rows)
        print(f"{path}: {len(rows)} rows", file=sys.stderr)

    count = write_unified_csv(args.output, all_rows)
    print(f"Wrote {count} combined rows to {args.output}")


if __name__ == "__main__":
    main()
