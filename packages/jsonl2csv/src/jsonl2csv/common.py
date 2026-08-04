"""Utilities shared by the format -> unified CSV converters."""

from __future__ import annotations

import csv
import gzip
import json
import random
import re
from pathlib import Path
from typing import Iterable, Iterator

UNIFIED_FIELDS = ["id", "source", "question", "response", "label", "label_datetime"]

GZIP_MAGIC = b"\x1f\x8b"


def open_maybe_gzip(path: str | Path):
    """Opens `path` in UTF-8 text mode, detecting gzip via magic bytes.

    Doesn't trust the file extension: some .json files in this kind of
    dataset are compressed and others aren't.
    """
    path = Path(path)
    with open(path, "rb") as probe:
        is_gzip = probe.read(2) == GZIP_MAGIC
    if is_gzip:
        return gzip.open(path, mode="rt", encoding="utf-8")
    return open(path, "rt", encoding="utf-8")


def iter_jsonl(path: str | Path) -> Iterator[dict]:
    """Iterates a JSONL file (one line = one JSON object), skipping blank lines."""
    with open_maybe_gzip(path) as fh:
        for lineno, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
                yield d
            except Exception as err:
                print(lineno)
                print(line)
                raise err

            


def slugify(text: str) -> str:
    """Turns a filename/free text into a slug suitable for --source."""
    stem = Path(text).stem
    stem = re.sub(r"\.json$", "", stem)
    stem = re.sub(r"^(evaluacion|responses)[-_]?", "", stem)
    stem = re.sub(r"[^a-zA-Z0-9]+", "-", stem).strip("-").lower()
    return stem or "source"


def make_unique_id(base: str, seen: dict[str, int]) -> str:
    """Returns `base`, or `base-2`, `base-3`, ... if already used in `seen`."""
    count = seen.get(base, 0) + 1
    seen[base] = count
    if count == 1:
        return base
    return f"{base}-{count}"


def apply_limit_and_sample(
    rows: list[dict], limit: int | None, sample: int | None, seed: int
) -> list[dict]:
    """Trims `rows` with --sample (random) and/or --limit (the first N)."""
    if sample is not None:
        rng = random.Random(seed)
        rows = rng.sample(rows, min(sample, len(rows)))
    if limit is not None:
        rows = rows[:limit]
    return rows


def write_unified_csv(path: str | Path, rows: Iterable[dict]) -> int:
    """Writes `rows` (dicts with the UNIFIED_FIELDS keys) to a unified CSV."""
    count = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=UNIFIED_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in UNIFIED_FIELDS})
            count += 1
    return count
