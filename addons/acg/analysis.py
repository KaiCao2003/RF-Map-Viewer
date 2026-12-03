"""Autocorrelogram of a single sorted unit in a recording session."""

from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from matplotlib.figure import Figure
    from pandas import Series


def _descriptors(folder: Path) -> list[Path]:
    if folder.name.startswith("Record Node "):
        layout = "experiment*/recording*/"
    elif folder.name.startswith("experiment") and folder.parent.name.startswith("Record Node "):
        layout = "recording*/"
    elif (folder / "structure.oebin").is_file():
        return [folder / "structure.oebin"]
    else:
        layout = "Record Node */experiment*/recording*/"
    return sorted(folder.glob(layout + "structure.oebin"))


def is_openephys_session(folder: Path) -> bool:
    return bool(_descriptors(folder))


def infer_document_sources(rf_path: Path, probe_name: str | None) -> tuple[Path, Path] | None:
    if not probe_name:
        return None
    for parent in rf_path.parents:
        match = re.fullmatch(r"(\d{6})_(\d+)", parent.name)
        if match:
            sorter = parent / "kilosort" / f"Probe{probe_name}" / f"kilosort_{int(match[2])}"
            if all((sorter / name).is_file() for name in ("spike_clusters.npy", "spike_times.npy")):
                choices = [folder for folder in (parent / match[1], parent) if _descriptors(folder)]
                if len(choices) == 1 and len(_descriptors(choices[0])) == 1:
                    return choices[0], sorter
            break
    return None


def _spike_vector(sort_dir: Path, name: str):
    import numpy as np

    values = np.load(sort_dir / name, mmap_mode="r")
    if (values.dtype.kind not in "iu" or values.ndim not in (1, 2)
            or values.ndim == 2 and 1 not in values.shape):
        raise ValueError(f"{name} must be an integer vector.")
    return values.reshape(-1)


def available_unit_ids(sort_dir: Path) -> list[int]:
    import numpy as np

    clusters = _spike_vector(sort_dir, "spike_clusters.npy")
    # Bound the temporary arrays used by unique for long recordings.
    chunk_size = 1_000_000
    ids = set()
    for start in range(0, clusters.size, chunk_size):
        ids.update(np.unique(clusters[start:start + chunk_size]).tolist())
    return sorted(ids)


def _sorter_params(sort_dir: Path) -> tuple[float | None, list[str]]:
    path = sort_dir / "params.py"
    if not path.is_file():
        return None, []
    rate, files = None, []
    # Phy's params.py is executable Python; only literal metadata is needed.
    for stmt in ast.parse(path.read_text(encoding="utf-8"), filename=str(path)).body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            continue
        key = getattr(stmt.targets[0], "id", None)
        if key not in ("sample_rate", "dat_path"):
            continue
        try:
            value = ast.literal_eval(stmt.value)
        except (SyntaxError, ValueError):
            if key == "sample_rate":
                raise ValueError("params.py sample_rate must be a positive numeric literal.") from None
            continue
        if key == "sample_rate":
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("params.py sample_rate must be a positive numeric literal.")
            rate = float(value)
        elif isinstance(value, str):
            files = [value]
        elif isinstance(value, (tuple, list)) and all(isinstance(p, str) for p in value):
            files = list(value)
    return rate, files


def _probe_name(name: str) -> str | None:
    match = re.search(r"(?:^|[. _-])probe[ _-]*([a-z]|[0-9]+)(?=$|[. _-])", name, re.I)
    return match[1].upper() if match else None


def _sample_count(directory: Path, stream: dict) -> int | None:
    import numpy as np

    for name in ("sample_numbers.npy", "timestamps.npy"):
        if (directory / name).is_file():
            return np.load(directory / name, mmap_mode="r").size
    binary = directory / "continuous.dat"
    if binary.is_file():
        return binary.stat().st_size // (2 * stream["num_channels"])
    return None


def _recording_stream(session_dir: Path, sort_dir: Path) -> tuple[float, int | None]:
    descriptors = _descriptors(session_dir)
    if not descriptors:
        raise ValueError("Choose an Open Ephys session containing a recording structure.oebin.")
    rate, files = _sorter_params(sort_dir)
    raw = sort_dir / files[0].replace("\\", "/") if len(files) == 1 else None
    direct_source = raw is not None and raw.name == "continuous.dat" and raw.parent.parent.name == "continuous"
    if direct_source:
        # The recording/stream tail survives copying files between acquisition hosts.
        descriptors = [p for p in descriptors if p.parent.parts[-3:] == raw.parents[2].parts[-3:]]
        if not descriptors:
            raise ValueError("Kilosort dat_path identifies a different Open Ephys recording.")
    if len(descriptors) != 1:
        raise ValueError("Multiple Open Ephys recordings found. Choose the exact recording folder and matching Kilosort output.")
    descriptor, = descriptors
    if descriptor.parent.parent.name.startswith("experiment") and descriptor.parents[2].name.startswith("Record Node "):
        oe_root = descriptor.parents[3]
    else:
        oe_root = descriptor.parent
    if direct_source and raw.is_file() and not descriptor.parent.samefile(raw.parents[2]):
        raise ValueError("Kilosort dat_path points to a different Open Ephys recording.")
    # Published per-recording splits can retain the original concatenation in params.py.
    split = re.fullmatch(r"kilosort_(\d+)", sort_dir.name)
    if split and sort_dir.parent.parent.name == "kilosort":
        owner = sort_dir.parents[2]
        raw_owner = next((p for p in (oe_root, oe_root.parent) if re.fullmatch(r"\d{6}_\d+", p.name)), None)
        if raw_owner and re.fullmatch(r"\d{6}_\d+", owner.name):
            if owner.name != raw_owner.name or int(owner.name.split("_")[1]) != int(split[1]):
                raise ValueError("This Kilosort split belongs to a different session.")
    elif len(files) > 1:
        raise ValueError("Kilosort lists multiple source files. Choose a single-recording split.")

    with descriptor.open(encoding="utf-8") as handle:
        streams = json.load(handle).get("continuous", [])
    candidates = []
    probe = _probe_name(sort_dir.parent.name) or _probe_name(sort_dir.name)
    for stream in streams:
        folder = stream["folder_name"].rstrip("/\\")
        name = stream.get("stream_name", folder)
        if re.search(r"ADC|(?:^|[. _-])LF(?:P)?(?:$|[. _-])", name + " " + folder, re.I):
            continue
        if direct_source and folder != raw.parent.name:
            continue
        stream_probe = _probe_name(name) or _probe_name(folder)
        if probe and stream_probe and probe != stream_probe:
            continue
        directory = descriptor.parent / "continuous" / folder
        frequency = stream.get("sample_rate")
        if type(frequency) not in (int, float) or not math.isfinite(frequency) or frequency <= 0:
            raise ValueError("The Open Ephys probe sample rate must be positive and finite.")
        candidates.append((frequency, directory, stream))
    if not candidates:
        raise ValueError("Could not identify a matching neural probe stream in the Open Ephys recording.")
    if rate is not None:
        candidates = [(hz, d, s) for hz, d, s in candidates if math.isclose(hz, rate, rel_tol=1e-8)]
    if not candidates:
        raise ValueError("Kilosort sample_rate differs from the Open Ephys neural probe sample rate.")
    if rate is None and len({hz for hz, _, _ in candidates}) > 1:
        raise ValueError("Multiple neural sample rates found. Choose a Kilosort folder with a matching sample_rate in params.py.")
    # Equal-rate probes give the same lag axis. Exclude samples only when
    # they are out of bounds for every plausible stream.
    lengths = [_sample_count(directory, stream) for _, directory, stream in candidates]
    return rate or candidates[0][0], max(lengths) if None not in lengths else None


def compute_autocorrelogram(
    session_dir: Path,
    sort_dir: Path,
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

    rate, sample_count = _recording_stream(session_dir, sort_dir)
    clusters = _spike_vector(sort_dir, "spike_clusters.npy")
    samples = _spike_vector(sort_dir, "spike_times.npy")
    if samples.size != clusters.size:
        raise ValueError("Spike samples and cluster assignments have different lengths.")
    if samples.size and (samples.min() < 0 or sample_count is not None and samples.max() >= sample_count):
        raise ValueError("Kilosort spike samples fall outside the selected Open Ephys recording. Choose its matching sorting folder.")
    times = samples[clusters == unit_id]
    if not times.size:
        raise ValueError(f"Unit {unit_id} has no spikes in this session.")
    times.sort()

    # A whole-bin ratio can land one float below its integer after ms conversion.
    half_bins = math.floor(math.nextafter(window_size / bin_size, math.inf))
    # Compare integer sample differences to bin boundaries on the sample clock.
    upper_edges = (np.arange(half_bins + 1) + 0.5) * (bin_size * rate)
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
    acg: Series, session_dir: Path, sort_dir: Path, bin_size: float, window_size: float,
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
        sorting = str(Path(sort_dir.parent.name) / sort_dir.name) if _probe_name(sort_dir.parent.name) else sort_dir.name
        ax.set(xlabel="Lag (ms)", ylabel="Conditional firing rate (Hz)",
               title=f"{session_dir.name} · {sorting} · Unit {acg.name}",
               xlim=(-window_size * 1000, window_size * 1000), ylim=(0, None))
    return figure
