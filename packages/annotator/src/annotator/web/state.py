"""In-memory state of the CSV being annotated: loading, atomic saving, and queries.

Generalized to N independently-configured output columns (see
web/outputs.py) instead of a single hardcoded label/label_datetime pair.
"""

from __future__ import annotations

import csv
import os
import threading
import uuid as uuid_mod
from pathlib import Path
from typing import Any

from .outputs import OutputColumnConfig


class AnnotationState:
    def __init__(
        self,
        csv_path: str | Path,
        output_columns: list[OutputColumnConfig],
        sample_columns: list[str],
    ):
        if not output_columns:
            raise ValueError("output_columns cannot be empty.")
        self.csv_path = Path(csv_path)
        self.output_columns = output_columns
        self._columns_by_name = {c.name: c for c in output_columns}
        self.sample_columns = sample_columns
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

        for col in self.output_columns:
            for extra in (col.name, col.datetime_column):
                if extra not in fieldnames:
                    fieldnames.append(extra)
        for row in rows:
            for col in self.output_columns:
                row.setdefault(col.name, "")
                row.setdefault(col.datetime_column, "")

        self.fieldnames = fieldnames
        self.rows = rows

    def total(self) -> int:
        return len(self.rows)

    def _row_is_complete(self, row: dict) -> bool:
        return all(row.get(col.name) for col in self.output_columns)

    def labeled_count(self) -> int:
        return sum(1 for row in self.rows if self._row_is_complete(row))

    def per_column_counts(self) -> dict[str, int]:
        """name -> how many rows have a non-empty value for that column
        alone. Backs the frontend's per-column progress display; the
        aggregate labeled_count/first_unlabeled_index/next_unlabeled_index
        still require ALL columns filled (a row counts as done only once
        every configured output column has a value)."""
        return {col.name: sum(1 for row in self.rows if row.get(col.name)) for col in self.output_columns}

    def first_unlabeled_index(self) -> int:
        for i, row in enumerate(self.rows):
            if not self._row_is_complete(row):
                return i
        return max(0, len(self.rows) - 1)

    def next_unlabeled_index(self, after: int) -> int | None:
        for i in range(after + 1, len(self.rows)):
            if not self._row_is_complete(self.rows[i]):
                return i
        return None

    def get_row(self, index: int) -> dict:
        if not 0 <= index < len(self.rows):
            raise IndexError(index)
        row = dict(self.rows[index])
        for col in self.output_columns:
            row[col.name] = col.decode_from_csv(row.get(col.name, ""))
        return {"index": index, **row}

    def set_values(self, index: int, values: dict[str, Any], when: str) -> dict:
        """Validates+writes one or more output columns' values in one atomic
        call. `values` may be a subset of self.output_columns (partial save
        is allowed -- filling one column now and another later is fine).
        Each touched column's OWN datetime_column is stamped with `when`;
        untouched columns are left as they were."""
        if not 0 <= index < len(self.rows):
            raise IndexError(index)
        unknown = set(values) - set(self._columns_by_name)
        if unknown:
            raise KeyError(f"Unknown output column(s): {sorted(unknown)}")

        encoded: dict[str, str] = {}
        for name, value in values.items():
            col = self._columns_by_name[name]
            normalized = col.validate_value(value)
            encoded[name] = col.encode_for_csv(normalized)

        with self._lock:
            for name, cell in encoded.items():
                col = self._columns_by_name[name]
                self.rows[index][name] = cell
                self.rows[index][col.datetime_column] = when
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
                state = AnnotationState(user.data_csv, project.output_columns, project.sample_columns)
                self._states[key] = state
            return state

    def evict(self, project_uuid: uuid_mod.UUID, user_uuid: uuid_mod.UUID) -> None:
        with self._lock:
            self._states.pop((project_uuid, user_uuid), None)

    def evict_project(self, project_uuid: uuid_mod.UUID) -> None:
        """Drops every cached AnnotationState for a project, regardless of
        user. Needed when the project's own dataset.* config was reloaded
        with different output_columns/sample_columns -- those are baked
        into an AnnotationState at construction time, so a cached instance
        must be thrown away and lazily rebuilt, not just left in place."""
        with self._lock:
            for key in list(self._states):
                if key[0] == project_uuid:
                    del self._states[key]

    def evict_keys_not_in(self, live_keys: set[tuple[uuid_mod.UUID, uuid_mod.UUID]]) -> None:
        with self._lock:
            for key in list(self._states):
                if key not in live_keys:
                    del self._states[key]
