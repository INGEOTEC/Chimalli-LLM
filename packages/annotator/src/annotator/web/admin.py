"""Progress and inter-annotator agreement aggregation for the admin
dashboard. There's no shared output column: each annotator has their own
private, full copy of the CSV (see web/workspace.py), so "the overlap so
far" is computed by intersecting row indices across each user's CSV, not
from a central table -- generalized to N independently-configured output
columns (see web/outputs.py), each with its own agreement metric depending
on its kind.
"""

from __future__ import annotations

import csv
import io
from typing import Any

from .outputs import OutputColumnConfig, OutputKind
from .registry import ProjectRecord


def load_output_values_by_user(project: ProjectRecord) -> dict[str, dict[str, dict[int, Any]]]:
    """output_column_name -> user_id -> {row_index: decoded_value}, only
    already-filled cells. Decoded per-kind via OutputColumnConfig.decode_from_csv
    (multi_select/bbox come back as lists, ranges as int/float, single_select
    as str) -- agreement metrics operate on decoded values.

    The row index (not an 'id' column) is used as the identifier shared
    across the different users' CSVs: they all start from an identical copy,
    in the same order, of project.input_csv (see
    web/workspace.py:ensure_user_workspace), so row i is always "the same
    row" in any copy -- without requiring the input dataset to have an id
    column.
    """
    result: dict[str, dict[str, dict[int, Any]]] = {col.name: {} for col in project.output_columns}
    for user_id, path in project.list_annotator_csvs().items():
        per_col: dict[str, dict[int, Any]] = {col.name: {} for col in project.output_columns}
        if path.exists():
            with open(path, "rt", newline="", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                for i, row in enumerate(reader):
                    for col in project.output_columns:
                        raw = row.get(col.name)
                        if raw:
                            per_col[col.name][i] = col.decode_from_csv(raw)
        for name, values in per_col.items():
            result[name][user_id] = values
    return result


def _total_rows(project: ProjectRecord) -> int:
    for path in project.list_annotator_csvs().values():
        if path.exists():
            with open(path, "rt", newline="", encoding="utf-8") as fh:
                return sum(1 for _ in csv.DictReader(fh))
    return 0


def _cohen_kappa(a: list, b: list) -> float:
    labels = sorted(set(a) | set(b), key=str)
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(label) / n) * (b.count(label) / n) for label in labels)
    if pe == 1.0:
        return 1.0
    return round((po - pe) / (1 - pe), 3)


def _fleiss_kappa(values_by_user: dict[str, dict[int, Any]], item_ids: list[int], users: list[str]) -> float:
    n_raters = len(users)
    n_items = len(item_ids)
    if n_items == 0 or n_raters < 2:
        return 0.0

    all_labels = sorted({values_by_user[u][i] for u in users for i in item_ids}, key=str)
    category_index = {label: idx for idx, label in enumerate(all_labels)}
    counts = [[0] * len(all_labels) for _ in range(n_items)]
    for row_i, item in enumerate(item_ids):
        for u in users:
            counts[row_i][category_index[values_by_user[u][item]]] += 1

    p_i = [sum(c * (c - 1) for c in row) / (n_raters * (n_raters - 1)) for row in counts]
    p_bar = sum(p_i) / n_items

    p_j = [sum(counts[row][j] for row in range(n_items)) / (n_items * n_raters) for j in range(len(all_labels))]
    pe_bar = sum(p * p for p in p_j)

    if pe_bar == 1.0:
        return 1.0
    return round((p_bar - pe_bar) / (1 - pe_bar), 3)


def _pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 2:
        return None
    mean_a, mean_b = sum(a) / n, sum(b) / n
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b))
    var_a = sum((x - mean_a) ** 2 for x in a)
    var_b = sum((y - mean_b) ** 2 for y in b)
    if var_a == 0 or var_b == 0:
        return None
    return round(cov / (var_a * var_b) ** 0.5, 3)


def _categorical_agreement(values_by_user: dict[str, dict[int, Any]]) -> dict[str, Any]:
    users = sorted(values_by_user)
    pairwise: dict[str, Any] = {}
    for i, u1 in enumerate(users):
        for u2 in users[i + 1 :]:
            common = set(values_by_user[u1]) & set(values_by_user[u2])
            if not common:
                pairwise[f"{u1}|{u2}"] = {"n_overlap": 0, "percent_agreement": None, "cohen_kappa": None}
                continue
            ordered = sorted(common)
            a = [values_by_user[u1][i] for i in ordered]
            b = [values_by_user[u2][i] for i in ordered]
            pairwise[f"{u1}|{u2}"] = {
                "n_overlap": len(common),
                "percent_agreement": round(100 * sum(x == y for x, y in zip(a, b)) / len(common), 1),
                "cohen_kappa": _cohen_kappa(a, b),
            }

    fleiss_kappa = None
    n_common_all = 0
    if len(users) >= 3:
        common_ids = set.intersection(*(set(values_by_user[u]) for u in users)) if users else set()
        n_common_all = len(common_ids)
        if common_ids:
            fleiss_kappa = _fleiss_kappa(values_by_user, sorted(common_ids), users)

    return {"kind": "single_select", "pairwise": pairwise, "fleiss_kappa": fleiss_kappa, "n_common_rows_all_users": n_common_all}


def _multiselect_agreement(values_by_user: dict[str, dict[int, Any]], choices: tuple[str, ...]) -> dict[str, Any]:
    users = sorted(values_by_user)
    pairwise: dict[str, Any] = {}
    for i, u1 in enumerate(users):
        for u2 in users[i + 1 :]:
            common = set(values_by_user[u1]) & set(values_by_user[u2])
            if not common:
                pairwise[f"{u1}|{u2}"] = {"n_overlap": 0, "mean_jaccard": None, "per_choice": {}}
                continue
            ordered = sorted(common)
            jaccards = []
            for idx in ordered:
                a_set, b_set = set(values_by_user[u1][idx]), set(values_by_user[u2][idx])
                union = a_set | b_set
                jaccards.append(1.0 if not union else len(a_set & b_set) / len(union))
            per_choice = {}
            for choice in choices:
                a = [choice in values_by_user[u1][idx] for idx in ordered]
                b = [choice in values_by_user[u2][idx] for idx in ordered]
                per_choice[choice] = {
                    "percent_agreement": round(100 * sum(x == y for x, y in zip(a, b)) / len(ordered), 1),
                    "cohen_kappa": _cohen_kappa(a, b),
                }
            pairwise[f"{u1}|{u2}"] = {
                "n_overlap": len(common),
                "mean_jaccard": round(sum(jaccards) / len(jaccards), 3),
                "per_choice": per_choice,
            }
    return {"kind": "multi_select", "pairwise": pairwise, "fleiss_kappa": None, "n_common_rows_all_users": 0}


def _numeric_agreement(values_by_user: dict[str, dict[int, Any]]) -> dict[str, Any]:
    users = sorted(values_by_user)
    pairwise: dict[str, Any] = {}
    for i, u1 in enumerate(users):
        for u2 in users[i + 1 :]:
            common = set(values_by_user[u1]) & set(values_by_user[u2])
            if not common:
                pairwise[f"{u1}|{u2}"] = {"n_overlap": 0, "mean_abs_diff": None, "pearson_r": None}
                continue
            ordered = sorted(common)
            a = [float(values_by_user[u1][idx]) for idx in ordered]
            b = [float(values_by_user[u2][idx]) for idx in ordered]
            pairwise[f"{u1}|{u2}"] = {
                "n_overlap": len(common),
                "mean_abs_diff": round(sum(abs(x - y) for x, y in zip(a, b)) / len(common), 3),
                "pearson_r": _pearson(a, b),
            }
    return {"kind": "numeric", "pairwise": pairwise, "fleiss_kappa": None, "n_common_rows_all_users": 0}


def _agreement_for_column(col: OutputColumnConfig, values_by_user: dict[str, dict[int, Any]]) -> dict[str, Any]:
    if col.kind is OutputKind.SINGLE_SELECT:
        return _categorical_agreement(values_by_user)
    if col.kind is OutputKind.MULTI_SELECT:
        return _multiselect_agreement(values_by_user, col.choices)
    if col.kind in (OutputKind.INT_RANGE, OutputKind.FLOAT_RANGE):
        return _numeric_agreement(values_by_user)
    # bbox: no automated agreement metric in this version (IoU-based
    # agreement is a materially bigger, separate problem, deliberately
    # deferred) -- the dashboard shows a "not computed" note instead.
    return {"kind": "bbox", "skipped": True}


def compute_agreement_all(project: ProjectRecord, values_by_user: dict[str, dict[str, dict[int, Any]]]) -> dict[str, Any]:
    return {col.name: _agreement_for_column(col, values_by_user[col.name]) for col in project.output_columns}


def compute_stats(project: ProjectRecord, values_by_user: dict[str, dict[str, dict[int, Any]]]) -> dict[str, Any]:
    total_rows = _total_rows(project)
    per_user = {}
    for user_id, user in project.users.items():
        per_column = {col.name: len(values_by_user[col.name].get(user_id, {})) for col in project.output_columns}
        filled_rows = (
            set.intersection(*(set(values_by_user[col.name].get(user_id, {})) for col in project.output_columns))
            if project.output_columns
            else set()
        )
        labeled = len(filled_rows)
        per_user[user_id] = {
            "name": user.name,
            "is_admin": user.is_admin,
            "labeled": labeled,
            "total": total_rows,
            "pct": round(100 * labeled / total_rows, 1) if total_rows else 0.0,
            "remaining": total_rows - labeled,
            "per_column": per_column,
        }
    is_final = total_rows > 0 and all(u["remaining"] == 0 for u in per_user.values())
    return {
        "total_rows": total_rows,
        "is_final": is_final,
        "per_user": per_user,
        "agreement": compute_agreement_all(project, values_by_user),
    }


def build_consolidated_csv(project: ProjectRecord) -> str:
    """Wide CSV: the dataset's base columns + <name>/<name>_datetime per
    output column per user, in the same row order as project.input_csv.
    Values are emitted as-stored (e.g. multi_select/bbox stay a raw JSON
    string) -- this export is a faithful wide merge, not a renormalized
    view; use stats/*.json for parsed values."""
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
        for col in project.output_columns:
            out_fields.append(f"{col.name}_{user_id}")
            out_fields.append(f"{col.datetime_column}_{user_id}")

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=out_fields)
    writer.writeheader()
    for i, base_row in enumerate(base_rows):
        out_row = dict(base_row)
        for user_id in user_ids:
            rows = per_user_rows.get(user_id) or []
            for col in project.output_columns:
                if i < len(rows):
                    out_row[f"{col.name}_{user_id}"] = rows[i].get(col.name, "")
                    out_row[f"{col.datetime_column}_{user_id}"] = rows[i].get(col.datetime_column, "")
                else:
                    out_row[f"{col.name}_{user_id}"] = ""
                    out_row[f"{col.datetime_column}_{user_id}"] = ""
        writer.writerow(out_row)
    return buf.getvalue()
