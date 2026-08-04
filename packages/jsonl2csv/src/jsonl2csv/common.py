"""Utilidades compartidas por los convertidores de formato -> CSV unico."""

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
    """Abre `path` en modo texto UTF-8, detectando gzip por magic bytes.

    No confia en la extension del archivo: algunos .json en este dataset
    estan comprimidos y otros no.
    """
    path = Path(path)
    with open(path, "rb") as probe:
        is_gzip = probe.read(2) == GZIP_MAGIC
    if is_gzip:
        return gzip.open(path, mode="rt", encoding="utf-8")
    return open(path, "rt", encoding="utf-8")


def iter_jsonl(path: str | Path) -> Iterator[dict]:
    """Itera un archivo JSONL (una linea = un objeto JSON), saltando lineas vacias."""
    with open_maybe_gzip(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def slugify(text: str) -> str:
    """Convierte un nombre de archivo/texto libre en un slug apto para --source."""
    stem = Path(text).stem
    stem = re.sub(r"\.json$", "", stem)
    stem = re.sub(r"^(evaluacion|responses)[-_]?", "", stem)
    stem = re.sub(r"[^a-zA-Z0-9]+", "-", stem).strip("-").lower()
    return stem or "source"


def make_unique_id(base: str, seen: dict[str, int]) -> str:
    """Devuelve `base`, o `base-2`, `base-3`, ... si ya se uso antes en `seen`."""
    count = seen.get(base, 0) + 1
    seen[base] = count
    if count == 1:
        return base
    return f"{base}-{count}"


def apply_limit_and_sample(
    rows: list[dict], limit: int | None, sample: int | None, seed: int
) -> list[dict]:
    """Recorta `rows` con --sample (aleatorio) y/o --limit (los primeros N)."""
    if sample is not None:
        rng = random.Random(seed)
        rows = rng.sample(rows, min(sample, len(rows)))
    if limit is not None:
        rows = rows[:limit]
    return rows


def write_unified_csv(path: str | Path, rows: Iterable[dict]) -> int:
    """Escribe `rows` (dicts con las claves de UNIFIED_FIELDS) a un CSV unico."""
    count = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=UNIFIED_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in UNIFIED_FIELDS})
            count += 1
    return count
