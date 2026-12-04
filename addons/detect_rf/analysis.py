"""Adapt an immutable viewer snapshot to the installed RF analysis package."""

from hashlib import sha256
from pathlib import Path

import numpy as np
from RF.rflocate import RFMap, RFMapList, RFResult, detect_rf, load_rf, save_rf, smooth_rf_maps

from rfmapping_viewer.rf_results import RFResultSource, load_saved_rf_result

from .gaussian_detection import detect_gaussian_rf


METHODS = {"Whole-map baseline": "global", "Bottom two rows": "bottom_row", "2D Gaussian": "gaussian"}


def detect(source, period, method, polarity, threshold, drop_bins, smooth=False):
    raw = RFMap(unit_index=source.unit_index, unit_id=source.unit_id, spike_counts=source.spike_counts,
                x_positions=source.x_positions, y_positions=source.y_positions, time_bin_edges_s=source.time_bin_edges_s,
                presentation_counts=source.presentation_counts, source_path=source.source_path,
                metadata={**source.metadata, "occupancyTimeSec": source.occupancy_time_s.tolist()})
    if method == "gaussian":
        return detect_gaussian_rf(raw, polarity=polarity, min_delta_bic=threshold, x_period=period)
    sigma = threshold if polarity == "excitatory" else -threshold
    rate = raw.to_firing_rate()
    if smooth:
        rate = smooth_rf_maps(RFMapList([rate], rate.source_path))[0]
    result = detect_rf(rate, sigma=sigma, reference=method, drop_bins=drop_bins, wrap_x=period is not None)
    # The analysis cache canonicalizes legacy recording filenames. A portable
    # viewer export must also match the actual document the user opened.
    path = str(raw.source_path)
    if result.manifest["source_path"] != path:
        manifest = dict(result.manifest, source_path=path)
        key = sha256((result.cache_key + "\0" + path).encode()).hexdigest()
        result = RFResult(result.mask_2d, result.center_2d, result.unit_ids, manifest, key)
    return result


def save_as(result, path, source_path):
    target = Path(path)
    if target.suffix.lower() != ".npz":
        raise ValueError("Choose an .npz filename for the detection result.")
    if target.resolve() == source_path.resolve() or (target.exists() and target.samefile(source_path)):
        raise ValueError("Choose a different filename from the source RF map.")
    if target.exists():
        try:
            previous = load_rf(target)
        except (ValueError, OSError, RuntimeError) as error:
            raise ValueError("Choose a new filename. This file already contains other data.") from error
        if len(previous.unit_ids) != 1:
            raise ValueError("Choose a new filename to preserve the existing multi-unit detection.")
    save_rf(result, target)


def open_result(path, doc, selection):
    x, y = doc.grid_axes
    source = RFResultSource(doc.path, doc.unit_ids, x, y, doc.time_bin_edges)
    saved = load_saved_rf_result(source, rf_type=None, path=path)
    if len(saved.unit_ids) != 1:
        raise ValueError("Open a single-unit detection in this panel.")
    if saved.unit_ids[0] != selection.unit_id:
        raise ValueError(f"Select unit {saved.unit_ids[0]} to open this detection.")
    t0, t1 = saved.manifest["time_range_s"]
    if not np.allclose((t0, t1), selection.time_range_s, rtol=0, atol=1e-12):
        raise ValueError(f"Set the RF time window to {t0 * 1000:g}–{t1 * 1000:g} ms to open this detection.")
    if "source_path" not in saved.manifest or not all(axis in saved.manifest for axis in ("x_positions", "y_positions")):
        raise ValueError("This result is missing its source or native grid.")
    params = saved.manifest["parameters"]
    if saved.manifest.get("detector_algorithm") == "poisson-gaussian-2d-v1":
        method = "gaussian"
        score = saved.manifest.get("gaussian")
        if not isinstance(score, dict) or not isinstance(score.get("delta_bic"), (int, float)) or "min_delta_bic" not in params:
            raise ValueError("This Gaussian result is missing its fit score or threshold.")
    else:
        method = params.get("reference")
        if method not in ("global", "bottom_row"):
            raise ValueError("This result uses a different detection method.")
        if "cluster_forming_z" not in params or "drop_bins" not in params:
            raise ValueError("This result is missing its baseline settings.")
    return RFResult(saved.mask, saved.center, saved.unit_ids, saved.manifest, saved.cache_key), method, saved.rf_type
