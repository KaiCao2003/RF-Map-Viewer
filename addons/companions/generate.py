"""Write RF viewer companions from a Kilosort sorting and its aligned AP recording."""

import csv
import json
import math
from pathlib import Path
import tempfile

import numpy as np


def _array(source, name):
    return np.load(source / (name + ".npy"), mmap_mode="r", allow_pickle=False)


def _ids(source, name):
    data = _array(source, name)
    # Kilosort also writes physical shank IDs in float32 geometry arrays.
    if name == "channel_shanks" and data.dtype.kind == "f":
        if (np.isfinite(data).all() and (data == np.trunc(data)).all()
                and (data >= 0).all() and (data < 2**63).all()):
            data = data.astype(np.int64)
    if data.dtype.kind not in "iu" or not (data.ndim == 1 or (data.ndim == 2 and 1 in data.shape)):
        raise ValueError(f"{name}.npy must contain one integer per entry.")
    return data.reshape(-1)


def _csv_file(path, columns, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(rows)


def _quality(source):
    for name, label in (("cluster_group.tsv", "group"), ("cluster_KSLabel.tsv", "KSLabel")):
        if (source / name).is_file():
            with (source / name).open(encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream, delimiter="\t")
                columns = rows.fieldnames or []
                if label not in columns and "KSLabel" in columns:
                    label = "KSLabel"
                if "cluster_id" not in columns or label not in columns:
                    raise ValueError(f"Invalid cluster labels in {name}.")
                return {int(row["cluster_id"]): row[label].strip() for row in rows}
    return {}


def _channel_table(path, channels, xy, shanks):
    _csv_file(path, ["channel_index", "channel_id", "raw_channel_index", "x_um", "y_um", "shank_id"],
              ((i, ch, ch, *point, shank) for i, (ch, point, shank) in enumerate(zip(channels, xy, shanks))))


def _unit_position(points, shanks, boundaries):
    if not np.isfinite(points).all():
        raise ValueError("Spike positions contain nonfinite coordinates.")
    assignments = np.searchsorted(boundaries, points[:, 0])
    # Match the pipeline's modal shank and its lower-ID tie break.
    ids, counts = np.unique(shanks[assignments], return_counts=True)
    return np.median(points[shanks[assignments] == ids[np.argmax(counts)]], axis=0)


def _write_wave_unit(folder, unit, raw, samples, channels, offsets, gain, rng):
    valid = samples[(samples >= -offsets[0]) & (samples < len(raw) - offsets[-1])]
    if not len(valid):
        raise ValueError(f"Unit {unit} has no complete waveform inside the recording.")
    # Cap random I/O per unit. Sorting selected times keeps reads in recording order.
    chosen = np.sort(rng.choice(valid, size=min(500, len(valid)), replace=False))
    total = np.zeros((len(offsets), len(channels)), dtype=np.float64)
    for sample in chosen:
        start = int(sample) + int(offsets[0])
        total += raw[start:start + len(offsets), :][:, channels]
    template = total * (gain / len(chosen))
    ptp = np.ptp(template, axis=0)
    indices = np.arange(len(offsets))
    directory = folder / f"Unit{unit}"
    directory.mkdir()
    np.savetxt(directory / "template_uv.csv.gz", np.column_stack((indices, template)),
               delimiter=",", header="sample_index," + ",".join(f"chidx_{i:03d}_uv" for i in range(len(channels))),
               comments="", fmt=["%d"] + ["%.9g"] * len(channels))
    np.savetxt(directory / "ptp_uv.csv.gz", np.column_stack((np.arange(len(channels)), channels, ptp)),
               delimiter=",", header="channel_index,channel_id,ptp_uv", comments="", fmt=["%d", "%d", "%.9g"])
    for kind, times in (("all", samples), ("selected", chosen)):
        np.savetxt(directory / f"spike_samples_{kind}.csv.gz", times, fmt="%d", header="sample_index", comments="")
    best = int(np.argmax(ptp))
    return len(chosen), float(np.ptp(chosen)) * 100 / len(raw), best, ptp[best]


def generate(source, destination, probe, *, positions=True, waveforms=True, good_only=True,
             raw_file=None, raw_channels=None, sample_rate=None, gain=None, single_shank=False, progress=lambda _: None):
    source, destination = Path(source), Path(destination)
    if probe not in ("ProbeA", "ProbeB") or not (positions or waveforms):
        raise ValueError("Select a probe and at least one output.")
    targets = {}
    if positions:
        targets["spike_position"] = destination / "spike_position" / probe
    if waveforms:
        targets["waveform"] = destination / "waveform" / probe
    for target in targets.values():
        if target.exists():
            raise FileExistsError(f"{target} already exists. Choose another output folder.")
    clusters = _ids(source, "spike_clusters")
    channels = _ids(source, "channel_map")
    xy = _array(source, "channel_positions")
    if xy.shape != (len(channels), 2) or not len(channels) or not np.isfinite(xy).all():
        raise ValueError("channel_positions.npy must contain one finite x/y pair per mapped channel.")
    if np.min(channels) < 0 or len(np.unique(channels)) != len(channels):
        raise ValueError("The channel map must contain unique, zero-based raw channel indices.")
    if (source / "channel_shanks.npy").exists():
        shanks = _ids(source, "channel_shanks")
        if len(shanks) != len(channels):
            raise ValueError("channel_shanks.npy and channel_map.npy differ in length.")
    elif single_shank:
        shanks = np.zeros(len(channels), dtype=int)
    else:
        raise ValueError("channel_shanks.npy is missing. Confirm single-shank geometry if applicable.")
    labels = _quality(source)
    order = np.argsort(clusters, kind="stable")
    units, starts, counts = np.unique(clusters[order], return_index=True, return_counts=True)
    groups = [(int(u), start, count) for u, start, count in zip(units, starts, counts)
              if not good_only or labels.get(int(u)) == "good"]
    if not groups:
        raise ValueError("No matching clusters. Check cluster labels or select all units.")
    if positions:
        points = _array(source, "spike_positions")
        if points.shape != (len(clusters), 2):
            raise ValueError("spike_positions.npy must contain one x/y pair per spike.")
        shank_ids = np.unique(shanks)
        centers = np.array([np.median(xy[shanks == s, 0]) for s in shank_ids])
        sorted_centers = np.argsort(centers)
        centers = centers[sorted_centers]
        if np.any(np.diff(centers) == 0):
            raise ValueError("Shanks must have distinct x centers to assign spike positions.")
        boundaries = (centers[1:] + centers[:-1]) / 2
    if waveforms:
        if not raw_file or not raw_channels or raw_channels < 1 or raw_channels <= int(np.max(channels)):
            raise ValueError("Select the matching int16 AP binary and specify its full channel count.")
        if any(v is None or not math.isfinite(v) or v <= 0 for v in (sample_rate, gain)):
            raise ValueError("Sampling rate and gain must be positive and finite.")
        raw = np.memmap(raw_file, dtype="<i2", mode="r")
        if raw.size % raw_channels:
            raise ValueError("The int16 file size is not a multiple of the raw channel count.")
        raw = raw.reshape(-1, raw_channels)
        times = _ids(source, "spike_times")
        if len(times) != len(clusters) or np.min(times) < 0 or np.max(times) >= len(raw):
            raise ValueError("Spike times must be sample indices in the selected recording.")
        before, after = round(sample_rate * 0.0005), round(sample_rate * 0.0015)
        if before < 1 or after < 1:
            raise ValueError("The sample rate is too low for a 0.5 ms pre / 1.5 ms post waveform.")
        offsets = np.arange(-before, after)
        rng = np.random.default_rng(0)

    # Publish only fully generated directories. Existing companions are read-only.
    with tempfile.TemporaryDirectory(dir=destination, prefix=".rfmap-companions-") as temporary:
        staging = Path(temporary)
        for kind in targets:
            (staging / kind).mkdir()
            _channel_table(staging / kind / "channels.csv", channels, xy, shanks)
        unit_positions, summaries = [], []
        for i, (unit, start, count) in enumerate(groups):
            progress(f"Unit {unit} ({i + 1}/{len(groups)})")
            idx = order[start:start + count]
            if positions:
                coords = _unit_position(points[idx], shank_ids[sorted_centers], boundaries)
                unit_positions.append([i, unit, float(coords[0]), float(coords[1])])
            if waveforms:
                used, coverage, best, peak = _write_wave_unit(staging / "waveform", unit, raw,
                                                              times[idx], channels, offsets, gain, rng)
                summaries.append([i, unit, labels.get(unit) or "unlabeled", count, used, coverage,
                                  best, channels[best], *xy[best], peak, f"Unit{unit}"])
        if positions:
            _csv_file(staging / "spike_position" / "positions.probe",
                      ["unit_index", "unit_id", "x_um", "y_um"], unit_positions)
        if waveforms:
            directory = staging / "waveform"
            _csv_file(directory / "waveform_time.csv", ["sample_index", "sample_offset", "time_ms"],
                      ((i, offset, offset * 1000 / sample_rate) for i, offset in enumerate(offsets)))
            _csv_file(directory / "units.csv", ["unit_index", "unit_id", "quality", "total_spike_count",
                      "selected_spike_count", "time_coverage_percent", "best_channel_index", "best_channel_id",
                      "best_channel_x_um", "best_channel_y_um", "max_ptp_uv", "unit_data_dir"], summaries)
            manifest = {"schema_name": "rfmapping-spikeinterface-waveforms", "schema_version": 4,
                        "session": {"probe": probe, "kilosort_dir": str(source), "raw_file": str(raw_file)},
                        "recording": {"sampling_frequency_hz": sample_rate, "num_frames": len(raw),
                                      "duration_minutes": len(raw) / sample_rate / 60, "raw_channels": raw_channels},
                        "units": {"scope": "good" if good_only else "all", "count": len(groups)},
                        "waveform": {"num_samples": len(offsets), "nbefore": before, "gain_to_uv": gain,
                                     "template_method": "mean_raw_ap_snippets", "pre_ms": 0.5, "post_ms": 1.5,
                                     "selection_method": "uniform", "max_spikes_per_unit": 500, "seed": 0},
                        "files": {"units": "units.csv"}}
            (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        published = []
        try:
            for kind, target in targets.items():
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    raise FileExistsError(f"{target} already exists.")
                (staging / kind).rename(target)
                published.append((kind, target))
        except OSError:
            for kind, target in published:
                target.rename(staging / kind)
            raise
    return list(targets.values())
