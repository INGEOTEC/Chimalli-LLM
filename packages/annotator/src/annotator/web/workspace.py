"""Auto-provisioning of a user's workspace: creates their private CSV (a
full copy of the project's input dataset, with every output column ensured)
the first time it's needed -- either during `annotator-init` or on the first
successful login of a user added later to config.toml.
"""

from __future__ import annotations

import csv
import os
import threading
from pathlib import Path

from .registry import ProjectRecord, UserRecord

_provision_lock = threading.Lock()


def ensure_user_workspace(project: ProjectRecord, user: UserRecord) -> Path:
    """Idempotent: if user.data_csv already exists, does nothing (just a
    Path.exists()). Otherwise, copies project.input_csv adding every output
    column's value/datetime columns if missing, with an atomic write
    (tmp + os.replace, same pattern as web/state.py)."""
    if user.data_csv.exists():
        return user.data_csv

    with _provision_lock:
        if user.data_csv.exists():
            return user.data_csv

        user.workdir.mkdir(parents=True, exist_ok=True)

        with open(project.input_csv, "rt", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            fieldnames = list(reader.fieldnames or [])
            rows = [dict(row) for row in reader]

        missing = set(project.sample_columns) - set(fieldnames)
        if missing:
            raise ValueError(
                f"{project.input_csv}: missing required columns {sorted(missing)}"
            )

        for col in project.output_columns:
            for extra in (col.name, col.datetime_column):
                if extra not in fieldnames:
                    fieldnames.append(extra)
        for row in rows:
            for col in project.output_columns:
                row.setdefault(col.name, "")
                row.setdefault(col.datetime_column, "")

        tmp_path = user.data_csv.with_name(user.data_csv.name + ".tmp")
        with open(tmp_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: row.get(key, "") for key in fieldnames})
        os.replace(tmp_path, user.data_csv)

    return user.data_csv
