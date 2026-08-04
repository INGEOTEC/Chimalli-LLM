"""Auto-provisioning del workspace de un usuario: crea su CSV privado (copia
completa del dataset de entrada del proyecto, con columnas de label
aseguradas) la primera vez que hace falta -- ya sea en `annotator-init` o en
el primer login exitoso de un usuario agregado despues al config.yaml.
"""

from __future__ import annotations

import csv
import os
import threading
from pathlib import Path

from .registry import ProjectRecord, UserRecord

_provision_lock = threading.Lock()


def ensure_user_workspace(project: ProjectRecord, user: UserRecord) -> Path:
    """Idempotente: si user.data_csv ya existe, no hace nada (solo un
    Path.exists()). Si no, copia project.input_csv agregando
    label_column/label_datetime_column si faltan, con escritura atomica
    (tmp + os.replace, mismo patron que web/state.py)."""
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
                f"{project.input_csv}: faltan columnas obligatorias {sorted(missing)}"
            )

        for extra in (project.label_column, project.label_datetime_column):
            if extra not in fieldnames:
                fieldnames.append(extra)
        for row in rows:
            row.setdefault(project.label_column, "")
            row.setdefault(project.label_datetime_column, "")

        tmp_path = user.data_csv.with_name(user.data_csv.name + ".tmp")
        with open(tmp_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: row.get(key, "") for key in fieldnames})
        os.replace(tmp_path, user.data_csv)

    return user.data_csv
