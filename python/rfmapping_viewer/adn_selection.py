"""Named ROI unit selections in physical probe coordinates and session storage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence

import numpy as np

from rfmapping_viewer.companions import ProbeGeometry
from rfmapping_viewer.constants import _RECORDING_SESSION_RE
from rfmapping_viewer.roi_files import (
    ADN_DTYPE, _existing_selection, load_adn_units, remember_roi, roi_name, save_adn_units,
)


def adn_selection_path(source: Path, label: str = "ROI") -> Path | None:
    """Locate a named ROI beside the RF recording, independently of its geometry source."""
    label = roi_name(label)
    for parent in source.parents:
        if _RECORDING_SESSION_RE.fullmatch(parent.name):
            return parent / "data" / f"{label}_unit.npy"
    return None


def remembered_roi(source: Path, preference: Path) -> str:
    try:
        return roi_name(json.loads(preference.read_text(encoding="utf-8")))
    except (OSError, ValueError, AttributeError, TypeError):
        path = adn_selection_path(source, "adn")
        return "adn" if path and _existing_selection(path).is_file() else "ROI"


def unit_ids_in_polygon(
    geometry: ProbeGeometry,
    vertices: Sequence[tuple[float, float]],
) -> list[int]:
    """Return unique unit IDs in geometry order, including the polygon boundary."""

    polygon = np.asarray(vertices, dtype=float)
    if polygon.ndim != 2 or polygon.shape[1] != 2 or len(polygon) < 3:
        raise ValueError("A selection needs at least three (x, y) vertices.")
    if not np.isfinite(polygon).all():
        raise ValueError("Selection vertices must be finite.")
    units = [
        unit
        for unit in geometry.positioned_units
        if np.isfinite(unit.x_um) and np.isfinite(unit.y_um)
    ]
    if not units:
        return []
    points = np.asarray([(unit.x_um, unit.y_um) for unit in units], dtype=float)
    x, y = points.T
    inside = np.zeros(len(units), dtype=bool)
    boundary = np.zeros(len(units), dtype=bool)
    for start, end in zip(polygon, np.roll(polygon, -1, axis=0)):
        x0, y0 = start
        dx, dy = end - start
        length = np.hypot(dx, dy)
        if length == 0:
            continue
        # Tolerance is in micrometres so rounding does not drop edge points.
        cross = (x - x0) * dy - (y - y0) * dx
        along = ((x - x0) * dx + (y - y0) * dy) / length
        boundary |= (
            (np.abs(cross) <= 1e-9 * length)
            & (along >= -1e-9)
            & (along <= length + 1e-9)
        )
        if dy != 0:
            inside ^= ((y0 > y) != (end[1] > y)) & (x < x0 + (y - y0) * dx / dy)
    return list(dict.fromkeys(
        unit.unit_id
        for unit, selected in zip(units, inside | boundary)
        if selected
    ))
