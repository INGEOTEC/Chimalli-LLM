"""Estado en memoria del CSV que se esta anotando: carga, guardado atomico y consultas."""

from __future__ import annotations

import csv
import os
import threading
from pathlib import Path


class AnnotationState:
    def __init__(self, csv_path: str | Path, labels: list[str]):
        if not labels or len(labels) > 10:
            raise ValueError("--labels debe tener entre 1 y 10 etiquetas (se mapean a las teclas 0-9).")
        self.csv_path = Path(csv_path)
        self.labels = labels
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        with open(self.csv_path, "rt", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            fieldnames = list(reader.fieldnames or [])
            rows = [dict(row) for row in reader]

        missing = {"question", "response"} - set(fieldnames)
        if missing:
            raise ValueError(f"{self.csv_path}: faltan columnas obligatorias {sorted(missing)}.")

        for extra in ("label", "label_datetime"):
            if extra not in fieldnames:
                fieldnames.append(extra)
        for row in rows:
            row.setdefault("label", "")
            row.setdefault("label_datetime", "")

        self.fieldnames = fieldnames
        self.rows = rows

    def total(self) -> int:
        return len(self.rows)

    def labeled_count(self) -> int:
        return sum(1 for row in self.rows if row.get("label"))

    def first_unlabeled_index(self) -> int:
        for i, row in enumerate(self.rows):
            if not row.get("label"):
                return i
        return max(0, len(self.rows) - 1)

    def next_unlabeled_index(self, after: int) -> int | None:
        for i in range(after + 1, len(self.rows)):
            if not self.rows[i].get("label"):
                return i
        return None

    def get_row(self, index: int) -> dict:
        if not 0 <= index < len(self.rows):
            raise IndexError(index)
        return {"index": index, **self.rows[index]}

    def set_label(self, index: int, label: str, when: str) -> dict:
        if label not in self.labels:
            raise ValueError(f"Etiqueta desconocida: {label!r}. Validas: {self.labels}")
        if not 0 <= index < len(self.rows):
            raise IndexError(index)
        with self._lock:
            self.rows[index]["label"] = label
            self.rows[index]["label_datetime"] = when
            self._save_locked()
        return self.get_row(index)

    def _save_locked(self) -> None:
        tmp_path = self.csv_path.with_name(self.csv_path.name + ".tmp")
        with open(tmp_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=self.fieldnames)
            writer.writeheader()
            for row in self.rows:
                writer.writerow({key: row.get(key, "") for key in self.fieldnames})
        os.replace(tmp_path, self.csv_path)
