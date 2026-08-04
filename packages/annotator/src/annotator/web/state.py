"""In-memory state of the CSV being annotated: loading, atomic saving, and queries.

Generalized from the original version: the sample columns and the
label/timestamp column are configurable per project instead of hardcoded to
question/response/label/label_datetime.
"""

from __future__ import annotations

import csv
import os
import threading
import uuid as uuid_mod
from pathlib import Path


class AnnotationState:
    def __init__(
        self,
        csv_path: str | Path,
        labels: list[str],
        sample_columns: list[str],
        label_column: str = "label",
        label_datetime_column: str = "label_datetime",
    ):
        if not labels or len(labels) > 10:
            raise ValueError("labels must have between 1 and 10 labels (mapped to keys 0-9).")
        self.csv_path = Path(csv_path)
        self.labels = labels
        self.sample_columns = sample_columns
        self.label_column = label_column
        self.label_datetime_column = label_datetime_column
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        with open(self.csv_path, "rt", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            fieldnames = list(reader.fieldnames or [])
            rows = [dict(row) for row in reader]

        missing = set(self.sample_columns) - set(fieldnames)
        if missing:
            raise ValueError(f"{self.csv_path}: missing required columns {sorted(missing)}.")

        for extra in (self.label_column, self.label_datetime_column):
            if extra not in fieldnames:
                fieldnames.append(extra)
        for row in rows:
            row.setdefault(self.label_column, "")
            row.setdefault(self.label_datetime_column, "")

        self.fieldnames = fieldnames
        self.rows = rows

    def total(self) -> int:
        return len(self.rows)

    def labeled_count(self) -> int:
        return sum(1 for row in self.rows if row.get(self.label_column))

    def first_unlabeled_index(self) -> int:
        for i, row in enumerate(self.rows):
            if not row.get(self.label_column):
                return i
        return max(0, len(self.rows) - 1)

    def next_unlabeled_index(self, after: int) -> int | None:
        for i in range(after + 1, len(self.rows)):
            if not self.rows[i].get(self.label_column):
                return i
        return None

    def get_row(self, index: int) -> dict:
        if not 0 <= index < len(self.rows):
            raise IndexError(index)
        return {"index": index, **self.rows[index]}

    def set_label(self, index: int, label: str, when: str) -> dict:
        if label not in self.labels:
            raise ValueError(f"Unknown label: {label!r}. Valid: {self.labels}")
        if not 0 <= index < len(self.rows):
            raise IndexError(index)
        with self._lock:
            self.rows[index][self.label_column] = label
            self.rows[index][self.label_datetime_column] = when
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


class StateCache:
    """Caches an AnnotationState per (project.uuid, user.uuid). A
    ProjectRegistry reload doesn't touch this cache directly -- only entries
    whose project/user no longer exists in the live registry get evicted
    (see web/auth.py, which is what knows the registry's current state)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._states: dict[tuple[uuid_mod.UUID, uuid_mod.UUID], AnnotationState] = {}

    def get_or_create(self, project, user) -> AnnotationState:
        key = (project.uuid, user.uuid)
        with self._lock:
            state = self._states.get(key)
            if state is None:
                state = AnnotationState(
                    user.data_csv,
                    project.labels,
                    project.sample_columns,
                    project.label_column,
                    project.label_datetime_column,
                )
                self._states[key] = state
            return state

    def evict(self, project_uuid: uuid_mod.UUID, user_uuid: uuid_mod.UUID) -> None:
        with self._lock:
            self._states.pop((project_uuid, user_uuid), None)

    def evict_keys_not_in(self, live_keys: set[tuple[uuid_mod.UUID, uuid_mod.UUID]]) -> None:
        with self._lock:
            for key in list(self._states):
                if key not in live_keys:
                    del self._states[key]
