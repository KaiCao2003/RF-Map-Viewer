"""Autocorrelogram of a single sorted unit in a recording session."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from matplotlib.figure import Figure
    from pandas import Series


def _spike_paths(session_dir: Path, probe_name: str) -> tuple[Path, Path]:
    recording_number = int(session_dir.name.rsplit("_", 1)[1])
    return (
        session_dir / "kilosort" / f"Probe{probe_name}" / f"kilosort_{recording_number}" / "spike_clusters.npy",
        session_dir / "data" / f"probe{probe_name}" / "adc_spike_time.npy",
    )


def available_probes(session_dir: Path) -> list[str]:
    return [
        probe for probe in ("A", "B")
        if all(path.is_file() for path in _spike_paths(session_dir, probe))
    ]


def available_unit_ids(session_dir: Path, probe_name: str) -> list[int]:
    import numpy as np

    cluster_path, _ = _spike_paths(session_dir, probe_name)
    clusters = np.load(cluster_path, mmap_mode="r").ravel()
    # Bound the temporary arrays used by unique for long recordings.
    chunk_size = 1_000_000
    ids = set()
    for start in range(0, clusters.size, chunk_size):
        ids.update(np.unique(clusters[start:start + chunk_size]).tolist())
    return sorted(ids)


def compute_autocorrelogram(
    session_dir: Path,
    probe_name: str,
    unit_id: int,
    bin_size: float = 0.001,
    window_size: float = 0.05,
) -> Series:
    """Return conditional rate (Hz) for full-width bins centered within ±window_size (s)."""
    for label, value in (("Bin size", bin_size), ("Window size", window_size)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{label} must be positive and finite.")

    import numpy as np
    import pandas as pd

    cluster_path, timestamp_path = _spike_paths(session_dir, probe_name)
    clusters = np.load(cluster_path, mmap_mode="r").ravel()
    # ADC timestamps are seconds, aligned row-for-row with Kilosort cluster IDs.
    timestamps = np.load(timestamp_path, mmap_mode="r").ravel()
    if timestamps.size != clusters.size:
        raise ValueError("Spike timestamps and cluster assignments have different lengths.")
    times = np.asarray(timestamps[clusters == unit_id], dtype=np.float64)
    if not times.size:
        raise ValueError(f"Unit {unit_id} has no spikes in this session.")
    if not np.isfinite(times).all():
        raise ValueError(f"Unit {unit_id} has non-finite spike timestamps.")
    times.sort()

    # A whole-bin ratio can land one float below its integer after ms conversion.
    half_bins = math.floor(math.nextafter(window_size / bin_size, math.inf))
    upper_edges = (np.arange(half_bins + 1) + 0.5) * bin_size
    counts = np.zeros(upper_edges.size, dtype=np.int64)
    # Visit each distinct pair once. With sorted times, a reference can drop out
    # permanently once its next partner is past the last bin.
    references = np.arange(times.size - 1)
    offset = 1
    while references.size:
        lags = times[references + offset] - times[references]
        inside = lags < upper_edges[-1]
        bins = np.searchsorted(upper_edges, lags[inside], side="right")
        counts += np.bincount(bins, minlength=counts.size)
        offset += 1
        references = references[inside & (references < times.size - offset)]

    # Each pair contributes both directed lags, including close or simultaneous
    # spikes sharing the central bin. A spike never contributes its own timestamp.
    counts[0] *= 2
    rates = np.concatenate((counts[:0:-1], counts)) / (times.size * bin_size)
    centers = np.arange(-half_bins, half_bins + 1) * bin_size
    return pd.Series(rates, index=centers, name=unit_id)


def make_autocorrelogram_figure(
    acg: Series, session_dir: Path, probe_name: str, bin_size: float, window_size: float,
) -> Figure:
    import matplotlib as mpl
    import numpy as np
    from matplotlib.figure import Figure

    mpl.rcParams["savefig.facecolor"] = "white"
    mpl.rcParams["savefig.transparent"] = False
    with mpl.rc_context({
        "figure.facecolor": "white", "axes.facecolor": "white",
        "axes.edgecolor": "#535b67", "axes.labelcolor": "#25282d",
        "axes.titlecolor": "#25282d", "text.color": "#25282d",
        "xtick.color": "#25282d", "ytick.color": "#25282d",
        "xtick.labelcolor": "inherit", "ytick.labelcolor": "inherit",
        "axes.grid": False, "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False,
    }):
        figure = Figure(figsize=(7, 4), layout="constrained")
        ax = figure.subplots()
        centers_ms = acg.index.to_numpy() * 1000
        width_ms = bin_size * 1000
        edges = np.append(centers_ms - width_ms / 2, centers_ms[-1] + width_ms / 2)
        ax.stairs(acg.to_numpy(), edges, fill=True, color="#294960")
        ax.grid(axis="y", color="#e2e6eb", linewidth=0.7)
        ax.axvline(0, color="#656d76", linestyle="--", linewidth=0.8)
        ax.set(xlabel="Lag (ms)", ylabel="Conditional firing rate (Hz)",
               title=f"{session_dir.parent.parent.name} · {session_dir.name} · Probe{probe_name} · Unit {acg.name}",
               xlim=(-window_size * 1000, window_size * 1000), ylim=(0, None))
    return figure
