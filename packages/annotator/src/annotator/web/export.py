"""Arma el ZIP de export consolidado que se descarga desde el dashboard de
administracion: consolidated_labels.csv + stats/*.json + copia cruda del CSV
de cada usuario, para trazabilidad."""

from __future__ import annotations

import io
import json
import zipfile

from .admin import build_consolidated_csv, compute_stats, load_labels_by_user
from .registry import ProjectRecord


def build_export_zip(project: ProjectRecord) -> bytes:
    labels_by_user = load_labels_by_user(project)
    stats = compute_stats(project, labels_by_user)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("consolidated_labels.csv", build_consolidated_csv(project))
        zf.writestr("stats/progress.json", json.dumps(stats["per_user"], indent=2, ensure_ascii=False))
        zf.writestr("stats/agreement.json", json.dumps(stats["agreement"], indent=2, ensure_ascii=False))
        for user_id, path in project.list_annotator_csvs().items():
            if path.exists():
                zf.writestr(f"users/{user_id}/data.csv", path.read_bytes())
    return buf.getvalue()
