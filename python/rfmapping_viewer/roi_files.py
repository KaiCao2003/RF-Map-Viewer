"""Portable ROI names, preferences and per-probe NumPy selection files."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable

import numpy as np


ADN_DTYPE = np.dtype([("probe", "U16"), ("unit_id", "i8")])


def roi_name(value: str) -> str:
    label = value.strip()
    if (not label or label in {".", ".."} or label.endswith(".")
            or len(label.encode("utf-8")) > 200
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', label)
            or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\.", label, re.I)):
        raise ValueError("Use a valid ROI filename without path separators or reserved characters.")
    return label


def _existing_selection(path: Path) -> Path:
    if path.name.casefold() == "adn_unit.npy" and not path.exists():
        for name in ("adn_unit.npy", "adn_neuron.npy"):
            legacy = path.with_name(name)
            if legacy.is_file():
                return legacy
    return path


def remember_roi(preference: Path, label: str) -> None:
    preference.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=preference.parent) as scratch:
        pending = Path(scratch) / preference.name
        pending.write_text(json.dumps(roi_name(label), ensure_ascii=False), encoding="utf-8")
        os.replace(pending, preference)


def _load_selection(path: Path) -> np.ndarray:
    path = _existing_selection(path)
    if not path.exists():
        return np.empty(0, dtype=ADN_DTYPE)
    rows = np.load(path, allow_pickle=False)
    if rows.ndim != 1 or rows.dtype != ADN_DTYPE:
        raise ValueError("ROI selection must contain probe (U16) and unit_id (int64) fields.")
    return rows


def load_adn_units(path: Path, probe_name: str) -> set[int]:
    rows = _load_selection(path)
    return set(map(int, rows["unit_id"][rows["probe"] == probe_name]))


def save_adn_units(path: Path, probe_name: str, unit_ids: Iterable[int]) -> None:
    """Replace this probe's annotation while preserving other probes in the session."""

    rows = _load_selection(path)
    ids = sorted(set(map(int, unit_ids)))
    selected = np.empty(len(ids), dtype=ADN_DTYPE)
    selected["probe"] = probe_name
    selected["unit_id"] = ids
    rows = np.concatenate((rows[rows["probe"] != probe_name], selected))
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        pending = Path(scratch) / path.name
        np.save(pending, rows, allow_pickle=False)
        os.replace(pending, path)
