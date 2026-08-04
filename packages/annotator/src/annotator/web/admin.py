"""Agregacion de progreso y acuerdo entre anotadores para el dashboard de
administracion. No hay una columna de label compartida: cada anotador tiene
su propia copia privada y completa del CSV (ver web/workspace.py), asi que
"el overlap hasta ahora" se calcula por interseccion de indices de fila entre
los CSV de cada usuario, no por una tabla central de labels.
"""

from __future__ import annotations

import csv
import io
from typing import Any

from .registry import ProjectRecord


def load_labels_by_user(project: ProjectRecord) -> dict[str, dict[int, str]]:
    """user_id -> {indice_de_fila: label}, solo filas ya etiquetadas.

    Se usa el indice de fila (no una columna 'id') como identificador comun
    entre los CSV de los distintos usuarios: todos parten de una copia
    identica y en el mismo orden de project.input_csv (ver
    web/workspace.py:ensure_user_workspace), asi que la fila i siempre es
    "la misma fila" en cualquier copia -- sin exigir que el dataset de
    entrada tenga una columna id.
    """
    result: dict[str, dict[int, str]] = {}
    for user_id, path in project.list_annotator_csvs().items():
        labels: dict[int, str] = {}
        if path.exists():
            with open(path, "rt", newline="", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                for i, row in enumerate(reader):
                    value = row.get(project.label_column)
                    if value:
                        labels[i] = value
        result[user_id] = labels
    return result


def _total_rows(project: ProjectRecord) -> int:
    for path in project.list_annotator_csvs().values():
        if path.exists():
            with open(path, "rt", newline="", encoding="utf-8") as fh:
                return sum(1 for _ in csv.DictReader(fh))
    return 0


def _cohen_kappa(a: list[str], b: list[str]) -> float:
    labels = sorted(set(a) | set(b))
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(label) / n) * (b.count(label) / n) for label in labels)
    if pe == 1.0:
        return 1.0
    return round((po - pe) / (1 - pe), 3)


def _fleiss_kappa(labels_by_user: dict[str, dict[int, str]], item_ids: list[int], users: list[str]) -> float:
    n_raters = len(users)
    n_items = len(item_ids)
    if n_items == 0 or n_raters < 2:
        return 0.0

    all_labels = sorted({labels_by_user[u][i] for u in users for i in item_ids})
    category_index = {label: idx for idx, label in enumerate(all_labels)}
    counts = [[0] * len(all_labels) for _ in range(n_items)]
    for row_i, item in enumerate(item_ids):
        for u in users:
            counts[row_i][category_index[labels_by_user[u][item]]] += 1

    p_i = [sum(c * (c - 1) for c in row) / (n_raters * (n_raters - 1)) for row in counts]
    p_bar = sum(p_i) / n_items

    p_j = [sum(counts[row][j] for row in range(n_items)) / (n_items * n_raters) for j in range(len(all_labels))]
    pe_bar = sum(p * p for p in p_j)

    if pe_bar == 1.0:
        return 1.0
    return round((p_bar - pe_bar) / (1 - pe_bar), 3)


def compute_agreement(labels_by_user: dict[str, dict[int, str]]) -> dict[str, Any]:
    users = sorted(labels_by_user)
    pairwise: dict[str, Any] = {}
    for i, u1 in enumerate(users):
        for u2 in users[i + 1 :]:
            common = set(labels_by_user[u1]) & set(labels_by_user[u2])
            if not common:
                pairwise[f"{u1}|{u2}"] = {"n_overlap": 0, "percent_agreement": None, "cohen_kappa": None}
                continue
            ordered = sorted(common)
            a = [labels_by_user[u1][i] for i in ordered]
            b = [labels_by_user[u2][i] for i in ordered]
            pairwise[f"{u1}|{u2}"] = {
                "n_overlap": len(common),
                "percent_agreement": round(100 * sum(x == y for x, y in zip(a, b)) / len(common), 1),
                "cohen_kappa": _cohen_kappa(a, b),
            }

    fleiss_kappa = None
    n_common_all = 0
    if len(users) >= 3:
        common_ids = set.intersection(*(set(labels_by_user[u]) for u in users)) if users else set()
        n_common_all = len(common_ids)
        if common_ids:
            fleiss_kappa = _fleiss_kappa(labels_by_user, sorted(common_ids), users)

    return {"pairwise": pairwise, "fleiss_kappa": fleiss_kappa, "n_common_rows_all_users": n_common_all}


def compute_stats(project: ProjectRecord, labels_by_user: dict[str, dict[int, str]]) -> dict[str, Any]:
    total_rows = _total_rows(project)
    per_user = {}
    for user_id, labels in labels_by_user.items():
        user = project.users[user_id]
        labeled = len(labels)
        per_user[user_id] = {
            "name": user.name,
            "is_admin": user.is_admin,
            "labeled": labeled,
            "total": total_rows,
            "pct": round(100 * labeled / total_rows, 1) if total_rows else 0.0,
            "remaining": total_rows - labeled,
        }
    is_final = total_rows > 0 and all(u["remaining"] == 0 for u in per_user.values())
    return {
        "total_rows": total_rows,
        "is_final": is_final,
        "per_user": per_user,
        "agreement": compute_agreement(labels_by_user),
    }


def build_consolidated_csv(project: ProjectRecord) -> str:
    """CSV ancho: columnas base del dataset + label/label_datetime por cada
    usuario, en el mismo orden de filas que project.input_csv."""
    with open(project.input_csv, "rt", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        base_fieldnames = list(reader.fieldnames or [])
        base_rows = [dict(row) for row in reader]

    per_user_rows: dict[str, list[dict]] = {}
    for user_id, path in project.list_annotator_csvs().items():
        if path.exists():
            with open(path, "rt", newline="", encoding="utf-8") as fh:
                per_user_rows[user_id] = [dict(row) for row in csv.DictReader(fh)]
        else:
            per_user_rows[user_id] = []

    user_ids = sorted(project.users)
    out_fields = list(base_fieldnames)
    for user_id in user_ids:
        out_fields.append(f"label_{user_id}")
        out_fields.append(f"label_{user_id}_datetime")

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=out_fields)
    writer.writeheader()
    for i, base_row in enumerate(base_rows):
        out_row = dict(base_row)
        for user_id in user_ids:
            rows = per_user_rows.get(user_id) or []
            if i < len(rows):
                out_row[f"label_{user_id}"] = rows[i].get(project.label_column, "")
                out_row[f"label_{user_id}_datetime"] = rows[i].get(project.label_datetime_column, "")
            else:
                out_row[f"label_{user_id}"] = ""
                out_row[f"label_{user_id}_datetime"] = ""
        writer.writerow(out_row)
    return buf.getvalue()
