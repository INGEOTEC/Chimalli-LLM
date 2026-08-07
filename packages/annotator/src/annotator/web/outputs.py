"""Parsing, validation, and per-kind semantics of dataset.output_columns:
the N independently-configured value columns each row is annotated with.

Modeled on web/rendering/types.py's ColumnTypeConfig/parse_column_types
pattern, but for the write/output side (the values an annotator saves),
never mixed with the read-only display/rendering pipeline. Kept in its own
module (not registry.py) because output-column parsing, per-kind value
validation, and per-kind CSV encoding are unrelated to rendering and would
otherwise crowd registry.py.

Cross-field validation that needs sample_columns/display_columns/
column_types (name collisions, bbox.source_column must be a display image
column) lives in registry.py::load_project instead, since this module
doesn't see those lists.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

MAX_SELECT_CHOICES = 10   # single_select: tied to the 0-9 keyboard shortcut
MAX_MULTI_CHOICES = 20    # multi_select/bbox: no keyboard constraint, just UI sanity
BBOX_SHAPE_TYPES = ("box", "point")


class OutputKind(str, Enum):
    SINGLE_SELECT = "single_select"
    MULTI_SELECT = "multi_select"
    INT_RANGE = "int_range"
    FLOAT_RANGE = "float_range"
    BBOX = "bbox"


class OutputColumnError(ValueError):
    """Invalid dataset.output_columns entry -- names the offending column/index."""


@dataclass(frozen=True)
class OutputColumnConfig:
    name: str
    label: str
    datetime_column: str
    kind: OutputKind
    choices: tuple[str, ...] | None = None       # single_select, multi_select, bbox
    min: float | None = None                      # int_range, float_range
    max: float | None = None
    step: float | None = None
    source_column: str | None = None              # bbox only
    shapes: tuple[str, ...] | None = None          # bbox only: subset of BBOX_SHAPE_TYPES

    def client_json(self) -> dict[str, Any]:
        """Client-safe subset sent in GET /api/state. No server-only fields."""
        out: dict[str, Any] = {
            "name": self.name,
            "label": self.label,
            "kind": self.kind.value,
            "datetime_column": self.datetime_column,
        }
        if self.choices is not None:
            out["choices"] = list(self.choices)
        if self.kind in (OutputKind.INT_RANGE, OutputKind.FLOAT_RANGE):
            out["min"] = self.min
            out["max"] = self.max
            out["step"] = self.step
        if self.kind is OutputKind.BBOX:
            out["source_column"] = self.source_column
            out["shapes"] = list(self.shapes or BBOX_SHAPE_TYPES)
        return out

    def validate_value(self, value: Any) -> Any:
        """Raises ValueError (message names self.name) if `value` isn't
        valid for this column; returns the normalized value to store. `None`
        is always valid for every kind and means "clear this column"."""
        if value is None:
            return None
        if self.kind is OutputKind.SINGLE_SELECT:
            if value not in self.choices:
                raise ValueError(f"{self.name}: unknown choice {value!r}, valid: {list(self.choices)}")
            return value
        if self.kind is OutputKind.MULTI_SELECT:
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"{self.name}: expected a list of choices, got {value!r}")
            unknown = set(value) - set(self.choices)
            if unknown:
                raise ValueError(f"{self.name}: unknown choice(s) {sorted(unknown)}, valid: {list(self.choices)}")
            return list(value)
        if self.kind in (OutputKind.INT_RANGE, OutputKind.FLOAT_RANGE):
            try:
                number = int(value) if self.kind is OutputKind.INT_RANGE else float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{self.name}: expected a number, got {value!r}")
            if not (self.min <= number <= self.max):
                raise ValueError(f"{self.name}: {number} out of range [{self.min}, {self.max}]")
            return number
        if self.kind is OutputKind.BBOX:
            return self._validate_shapes(value)
        raise AssertionError(f"unhandled OutputKind: {self.kind}")

    def _validate_shapes(self, value: Any) -> list[dict]:
        if not isinstance(value, (list, tuple)):
            raise ValueError(f"{self.name}: expected a list of shapes, got {value!r}")
        allowed_shapes = set(self.shapes or BBOX_SHAPE_TYPES)
        out = []
        for i, shape in enumerate(value):
            if not isinstance(shape, dict):
                raise ValueError(f"{self.name}[{i}]: expected an object, got {shape!r}")
            shape_id = shape.get("id")
            shape_type = shape.get("type")
            label = shape.get("label")
            if not isinstance(shape_id, str) or not shape_id:
                raise ValueError(f"{self.name}[{i}]: missing/invalid 'id'")
            if shape_type not in allowed_shapes:
                raise ValueError(f"{self.name}[{i}]: shape type {shape_type!r} not allowed, valid: {sorted(allowed_shapes)}")
            if label is not None and label not in self.choices:
                raise ValueError(f"{self.name}[{i}]: unknown label {label!r}, valid: {list(self.choices)}")
            try:
                x, y = float(shape["x"]), float(shape["y"])
            except (KeyError, TypeError, ValueError):
                raise ValueError(f"{self.name}[{i}]: missing/invalid x/y")
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise ValueError(f"{self.name}[{i}]: x/y must be within [0,1]")
            normalized = {"id": shape_id, "type": shape_type, "x": x, "y": y, "label": label}
            if shape_type == "box":
                try:
                    w, h = float(shape["w"]), float(shape["h"])
                except (KeyError, TypeError, ValueError):
                    raise ValueError(f"{self.name}[{i}]: box missing/invalid w/h")
                if w < 0 or h < 0 or x + w > 1.0 or y + h > 1.0:
                    raise ValueError(f"{self.name}[{i}]: box extends outside [0,1]")
                normalized["w"] = w
                normalized["h"] = h
            out.append(normalized)
        return out

    def encode_for_csv(self, value: Any) -> str:
        if value is None:
            return ""
        if self.kind is OutputKind.SINGLE_SELECT:
            return value
        if self.kind is OutputKind.MULTI_SELECT:
            return json.dumps(sorted(value)) if value else ""
        if self.kind in (OutputKind.INT_RANGE, OutputKind.FLOAT_RANGE):
            return str(value)
        if self.kind is OutputKind.BBOX:
            return json.dumps(value) if value else ""
        raise AssertionError(f"unhandled OutputKind: {self.kind}")

    def decode_from_csv(self, raw: str) -> Any:
        if not raw:
            return [] if self.kind in (OutputKind.MULTI_SELECT, OutputKind.BBOX) else None
        if self.kind is OutputKind.MULTI_SELECT:
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return []
        if self.kind is OutputKind.BBOX:
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return []
        if self.kind is OutputKind.INT_RANGE:
            try:
                return int(raw)
            except ValueError:
                return None
        if self.kind is OutputKind.FLOAT_RANGE:
            try:
                return float(raw)
            except ValueError:
                return None
        return raw


def _parse_choices(spec: dict, name: str, max_choices: int) -> tuple[str, ...]:
    choices = spec.get("choices")
    if not choices or not isinstance(choices, (list, tuple)):
        raise OutputColumnError(f"dataset.output_columns[{name}]: 'choices' is required and must be a non-empty list")
    if len(choices) > max_choices:
        raise OutputColumnError(f"dataset.output_columns[{name}]: at most {max_choices} choices allowed")
    choices = tuple(str(c) for c in choices)
    if len(set(choices)) != len(choices):
        raise OutputColumnError(f"dataset.output_columns[{name}]: duplicate choices")
    return choices


def parse_output_columns(raw: list[dict] | None) -> list[OutputColumnConfig]:
    """Parses+validates dataset.output_columns (order preserved). Raises
    OutputColumnError naming the offending column/index on any problem."""
    raw = raw or []
    out: list[OutputColumnConfig] = []
    for idx, spec in enumerate(raw):
        spec = dict(spec or {})
        name = spec.get("name")
        if not name or not isinstance(name, str):
            raise OutputColumnError(f"dataset.output_columns[{idx}]: 'name' is required")
        label = spec.get("label") or name
        datetime_column = spec.get("datetime_column") or f"{name}_datetime"

        kind_raw = spec.get("kind")
        try:
            kind = OutputKind(kind_raw)
        except ValueError:
            raise OutputColumnError(f"dataset.output_columns[{name}]: invalid kind {kind_raw!r}")

        choices = None
        min_ = max_ = step = None
        source_column = None
        shapes = None

        if kind is OutputKind.SINGLE_SELECT:
            choices = _parse_choices(spec, name, MAX_SELECT_CHOICES)
        elif kind is OutputKind.MULTI_SELECT:
            choices = _parse_choices(spec, name, MAX_MULTI_CHOICES)
        elif kind in (OutputKind.INT_RANGE, OutputKind.FLOAT_RANGE):
            min_, max_ = spec.get("min"), spec.get("max")
            if min_ is None or max_ is None:
                raise OutputColumnError(f"dataset.output_columns[{name}]: 'min'/'max' are required")
            if kind is OutputKind.INT_RANGE:
                if not (isinstance(min_, int) and isinstance(max_, int)):
                    raise OutputColumnError(f"dataset.output_columns[{name}]: int_range 'min'/'max' must be integers")
                step = spec.get("step", 1)
                if not isinstance(step, int):
                    raise OutputColumnError(f"dataset.output_columns[{name}]: int_range 'step' must be an integer")
            else:
                step = spec.get("step")
                if step is not None:
                    step = float(step)
            min_, max_ = float(min_), float(max_)
            if min_ >= max_:
                raise OutputColumnError(f"dataset.output_columns[{name}]: 'min' must be < 'max'")
            if step is not None and step <= 0:
                raise OutputColumnError(f"dataset.output_columns[{name}]: 'step' must be > 0")
        elif kind is OutputKind.BBOX:
            source_column = spec.get("source_column")
            if not source_column or not isinstance(source_column, str):
                raise OutputColumnError(f"dataset.output_columns[{name}]: bbox requires 'source_column'")
            choices = _parse_choices(spec, name, MAX_MULTI_CHOICES)
            shapes_raw = spec.get("shapes") or list(BBOX_SHAPE_TYPES)
            shapes = tuple(str(s) for s in shapes_raw)
            unknown_shapes = set(shapes) - set(BBOX_SHAPE_TYPES)
            if unknown_shapes:
                raise OutputColumnError(
                    f"dataset.output_columns[{name}]: unknown shape type(s) {sorted(unknown_shapes)}"
                )

        out.append(
            OutputColumnConfig(
                name=name, label=label, datetime_column=datetime_column, kind=kind,
                choices=choices, min=min_, max=max_, step=step,
                source_column=source_column, shapes=shapes,
            )
        )

    names_seen = set()
    for col in out:
        for claimed in (col.name, col.datetime_column):
            if claimed in names_seen:
                raise OutputColumnError(f"dataset.output_columns: duplicate column name {claimed!r}")
            names_seen.add(claimed)

    return out


__all__ = ["OutputKind", "OutputColumnConfig", "OutputColumnError", "parse_output_columns", "BBOX_SHAPE_TYPES"]
