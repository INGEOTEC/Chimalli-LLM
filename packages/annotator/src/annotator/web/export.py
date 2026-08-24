"""Builds the consolidated export ZIP downloaded from the admin dashboard:
consolidated_labels.csv + stats/*.json + a raw copy of each user's CSV, for
traceability."""

from __future__ import annotations

import io
import json
import zipfile

from datetime import datetime

from .admin import build_consolidated_csv, compute_stats, load_output_values_by_user
from .registry import ProjectRecord


def build_export_zip(project: ProjectRecord) -> bytes:
    values_by_user = load_output_values_by_user(project)
    stats = compute_stats(project, values_by_user)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("consolidated_labels.csv", build_consolidated_csv(project))
        zf.writestr("stats/progress.json", json.dumps(stats["per_user"], indent=2, ensure_ascii=False))
        zf.writestr("stats/agreement.json", json.dumps(stats["agreement"], indent=2, ensure_ascii=False))
        for user_id, path in project.list_annotator_csvs().items():
            if path.exists():
                zf.writestr(f"users/{user_id}/data.csv", path.read_bytes())
    return buf.getvalue()


def build_group_export_zip(group_name: str, projects: list[ProjectRecord]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        summary = {
            "group": group_name,
            "exported_at": datetime.now().isoformat(),
            "projects": [
                {
                    "slug": p.url,
                    "name": p.name,
                    "users": [u.user_id for u in p.users.values()],
                    "output_columns": [col.name for col in p.output_columns],
                }
                for p in projects
            ],
        }
        zf.writestr("group_summary.json", json.dumps(summary, indent=2, ensure_ascii=False))

        for project in projects:
            prefix = project.url
            values_by_user = load_output_values_by_user(project)
            stats = compute_stats(project, values_by_user)

            zf.writestr(f"{prefix}/consolidated_labels.csv", build_consolidated_csv(project))
            zf.writestr(f"{prefix}/stats/progress.json", json.dumps(stats["per_user"], indent=2, ensure_ascii=False))
            zf.writestr(f"{prefix}/stats/agreement.json", json.dumps(stats["agreement"], indent=2, ensure_ascii=False))
            for user_id, path in project.list_annotator_csvs().items():
                if path.exists():
                    zf.writestr(f"{prefix}/users/{user_id}/data.csv", path.read_bytes())
    return buf.getvalue()

