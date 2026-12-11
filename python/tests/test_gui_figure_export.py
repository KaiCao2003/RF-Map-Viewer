from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rfmapping_gui
import rfmapping_viewer.rf_model as rf_model_module
import rfmapping_viewer.companions as companions_module
import rfmapping_viewer.constants as constants_module
import rfmapping_viewer.export_inputs as export_inputs_module
import rfmapping_viewer.figure_composer as figure_composer_module
from test_rf_dataset import _write_dataset

from rfmapping_viewer.figure_export import (
    ExportPage,
    ExportPlan,
    FigureFormat,
    PlotKind,
    PlotSpec,
    render_live_preview,
)
from rfmapping_viewer.figure_composer import (
    GUIFigureDataProvider,
    FigureViewerSnapshot,
)
from addons.advanced_output.plot_options import resolve_pages
from addons.advanced_output.studio import (
    FigureExportWindow, composer_unit_checkbox_hit, composer_unit_selection_after_click,
)
from rfmapping_viewer.constants import (
    POLAR_RADIUS_MODES,
    VALUE_MODE_COUNT,
)
from rfmapping_viewer.rf_model import (
    RFMappingData,
)


POSIX_CSV_PUBLICATION_ONLY = pytest.mark.skipif(
    os.name == "nt",
    reason="exercises descriptor-pinned CSV directory fsync behavior",
)


@POSIX_CSV_PUBLICATION_ONLY
def test_atomic_csv_publish_replaces_only_after_fsync(tmp_path: Path, monkeypatch) -> None:
    destination = tmp_path / "displayed.csv"
    destination.write_text("old\n", encoding="utf-8")
    calls: list[str] = []
    real_fsync = os.fsync
    real_replace = os.replace

    def tracked_fsync(descriptor: int) -> None:
        calls.append("fsync")
        real_fsync(descriptor)

    def tracked_replace(*args, **kwargs) -> None:
        calls.append("replace")
        real_replace(*args, **kwargs)

    monkeypatch.setattr(rfmapping_gui.os, "fsync", tracked_fsync)
    monkeypatch.setattr(rfmapping_gui.os, "replace", tracked_replace)
    export_inputs_module._atomic_write_csv(destination, lambda writer: writer.writerow(["new"]))

    assert destination.read_text(encoding="utf-8") == "new\n"
    assert calls == ["fsync", "fsync", "replace", "fsync"]
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


def test_atomic_csv_write_failure_preserves_existing_file(tmp_path: Path) -> None:
    destination = tmp_path / "displayed.csv"
    destination.write_bytes(b"previous export\n")

    def fail_after_header(writer) -> None:
        writer.writerow(["partial"])
        raise OSError("injected write failure")

    with np.testing.assert_raises_regex(OSError, "injected write failure"):
        export_inputs_module._atomic_write_csv(destination, fail_after_header)

    assert destination.read_bytes() == b"previous export\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


def test_atomic_csv_rejects_symlink_destination(tmp_path: Path) -> None:
    victim = tmp_path / "victim.csv"
    victim.write_text("do not replace\n", encoding="utf-8")
    destination = tmp_path / "displayed.csv"
    try:
        destination.symlink_to(victim)
    except OSError:
        if os.name == "nt":
            pytest.skip("Windows runner does not grant symlink creation privilege")
        raise

    with np.testing.assert_raises_regex(ValueError, "regular file"):
        export_inputs_module._atomic_write_csv(
            destination, lambda writer: writer.writerow(["new"]),
        )
    assert victim.read_text(encoding="utf-8") == "do not replace\n"


def test_atomic_csv_path_backend_publishes_and_overwrites(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(export_inputs_module, "_USE_PATH_CSV_PUBLICATION", True)
    destination = tmp_path / "displayed.csv"

    export_inputs_module._atomic_write_csv(
        destination,
        lambda writer: writer.writerow(["first"]),
    )
    export_inputs_module._atomic_write_csv(
        destination,
        lambda writer: writer.writerow(["second"]),
    )

    assert destination.read_text(encoding="utf-8") == "second\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


def test_atomic_csv_path_backend_detects_destination_race(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(export_inputs_module, "_USE_PATH_CSV_PUBLICATION", True)
    destination = tmp_path / "displayed.csv"

    def race() -> None:
        destination.write_text("other writer\n", encoding="utf-8")

    with np.testing.assert_raises_regex(RuntimeError, "destination changed"):
        export_inputs_module._atomic_write_csv(
            destination,
            lambda writer: writer.writerow(["ours"]),
            before_publish=race,
        )

    assert destination.read_text(encoding="utf-8") == "other writer\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


def _write_fixture(tmp_path: Path) -> Path:
    counts = np.asarray(
        [
            [
                [[0, 1, 2, 3], [1, 0, 4, 1], [0, 0, 0, 0]],
                [[4, 3, 2, 1], [1, 2, 1, 2], [0, 5, 0, 5]],
            ],
            [
                [[2, 0, 2, 0], [3, 1, 0, 1], [1, 1, 1, 1]],
                [[0, 2, 0, 2], [5, 4, 3, 2], [2, 1, 2, 1]],
            ],
        ],
        dtype=np.int64,
    )
    payload = {
        "unitsSpikeCounts": counts.tolist(),
        "unitsSpikeCountsSize": list(counts.shape),
        "unitPool": [17, 42],
        "xPositions": [-12.0, 0.0, 12.0],
        "yPositions": [-6.0, 6.0],
        "timeBinEdges": [-0.1, 0.0, 0.1, 0.2, 0.3],
        "responseUnits": "spike_count",
        "responseNormalization": "none",
        "spikeCountDefinition": (
            "each_qualifying_trial_contributes_once_per_final_spatial_bin"
        ),
        "occupancyTimeSec": [[0.2, 0.2, 0.2], [0.2, 0.2, 0.2]],
        "stimulusPresentationCounts": [[4, 4, 4], [4, 4, 4]],
        "occupancyTimeSecSize": [2, 3],
        "occupancyTimeDefinition": (
            "sum_of_qualifying_trial_durations_per_final_spatial_bin"
        ),
    }
    path = tmp_path / "unitsSpikeCounts_fixture.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.mark.parametrize("filename,metadata,expected", [
    ("renamed", {"isRotation": True, "isFineResolution": True, "screenDeg": 270}, ("px", "°", 270, True)),
    ("renamed", {"isBackgroundMoving": True, "isFineResolution": False}, ("°", "°", 36, True)),
    ("egocentric_unitsSpikeCounts_260630_3", {}, ("px", "°", 360, True)),
    ("rotation_30_unitsSpikeCounts_260630_3", {}, ("°", "°", 36, True)),
    ("allocentric_pixelbins_unitsSpikeCounts_260630_3", {}, ("°", "°", 36, True)),
    ("regular_unitsSpikeCounts_260630_3", {}, ("°", "°", 36, True)),
    ("bar_3deg_260630_3", {}, ("°", "°", 36, False)),
    ("custom", {"xUnits": "cm", "yUnits": "deg"}, ("cm", "°", None, False)),
    ("custom", {"xUnits": "px"}, ("px", "", None, False)),
    ("custom", {}, ("", "", 36, False)),
])
def test_rf_figure_axes_follow_source_geometry(tmp_path, filename, metadata, expected):
    source = _write_fixture(tmp_path)
    payload = json.loads(source.read_text())
    payload.update(metadata)
    if expected[0] == "px":
        payload["xPositions"] = [0, 1, 2]
    path = tmp_path / f"{filename}.json"
    path.write_text(json.dumps(payload))
    data = RFMappingData(path)
    assert figure_composer_module._rf_figure_axes(data) == expected


@pytest.mark.parametrize("groups,expected_y", [(((1, 1), (0, 0)), (0, 12)), (((0, 1),), (6,))])
def test_poster_cartesian_ticks_match_native_row_groups(tmp_path, groups, expected_y):
    data = RFMappingData(_write_fixture(tmp_path))
    snapshot = replace(_snapshot(), y_groups=groups, x_unit="°", y_unit="°", square_stimulus=True)
    plots = tuple(PlotSpec(kind) for kind in (
        PlotKind.RF_CARTESIAN, PlotKind.DELAY_CARTESIAN, PlotKind.RGB_CARTESIAN,
        PlotKind.RF_POLAR, PlotKind.TIMELINE_CURRENT,
    ))
    detailed, clean = resolve_pages(
        data, snapshot, (ExportPage("Detailed", plots), ExportPage("Poster", plots, include_details=False)), None,
    )
    for raw, poster in zip(detailed.plots[:3], clean.plots[:3]):
        assert "x_label" not in raw.options and "y_label" not in raw.options
        assert poster.options["x_label"] == "Azimuth" and poster.options["y_label"] == "Elevation"
        assert tuple(poster.options["y_values"]) == expected_y
        assert tuple(raw.options["y_values"]) == tuple(6 - y for y in expected_y)
    assert clean.plots[3:] == detailed.plots[3:]
    provider = GUIFigureDataProvider(data, snapshot)
    assert provider(17, clean.plots[0]).data == provider(17, detailed.plots[0]).data
    assert data.y_positions == [-6, 6]


def test_uncalibrated_pixel_positions_remain_available_in_cartesian(tmp_path):
    data = RFMappingData(_write_fixture(tmp_path))
    snapshot = replace(_snapshot(), x_unit="px", total_degrees=None)
    provider = GUIFigureDataProvider(data, snapshot)
    assert provider(17, PlotSpec(PlotKind.RF_CARTESIAN)).options["x_unit"] == "px"
    polar = provider(17, PlotSpec(PlotKind.RF_POLAR))
    assert "unavailable" in polar.data
    assert polar.options["unavailable_label"] == "No angular calibration"


def _write_probe_fixture(tmp_path: Path) -> tuple[Path, Path]:
    data_root = tmp_path / "260630_3" / "data"
    rf_parent = data_root / "rfmapping" / "good" / "-100_400_1ms" / "ProbeA"
    rf_parent.mkdir(parents=True)
    rf_path = _write_fixture(rf_parent)
    positions_path = data_root / "spike_position" / "ProbeA" / "positions.csv"
    positions_path.parent.mkdir(parents=True)
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n"
        "0,17,7.5,120.0\n"
        "1,42,15.0,240.0\n",
        encoding="utf-8",
    )
    channels_path = data_root / "waveform" / "ProbeA" / "channels.csv"
    channels_path.parent.mkdir(parents=True)
    channels_path.write_text(
        "channel_index,channel_id,raw_channel_index,x_um,y_um,shank_id\n"
        "0,10,0,0.0,0.0,0\n"
        "1,11,1,20.0,20.0,0\n",
        encoding="utf-8",
    )
    return rf_path, positions_path


_WAVEFORM_CHANNELS = (
    (0, 100, 0, 0.0, 120.0, 0),
    (1, 101, 1, 0.0, 90.0, 0),
    (2, 102, 2, 0.0, 60.0, 0),
    (3, 103, 3, 0.0, 30.0, 0),
    (4, 104, 4, 0.0, 0.0, 0),
    (5, 105, 5, 20.0, 61.0, 0),
    (6, 106, 6, 40.0, 60.0, 1),
)
_WAVEFORM_TIMES_MS = (-0.5, -0.25, 0.0, 0.25)


def _write_csv_rows(
    path: Path,
    header: tuple[str, ...],
    rows: list[tuple[object, ...]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _write_waveform_fixture(
    tmp_path: Path,
    *,
    unit_ids: tuple[int, ...] = (17, 42),
) -> tuple[Path, Path]:
    """Write an independent, minimal public schema-v4 waveform artifact."""

    data_root = tmp_path / "260630_3" / "data"
    rf_parent = data_root / "rfmapping" / "good" / "-100_400_1ms" / "ProbeA"
    rf_parent.mkdir(parents=True)
    rf_path = _write_fixture(rf_parent)
    artifact = data_root / "waveform" / "ProbeA"
    artifact.mkdir(parents=True)
    manifest = {
        "schema_name": "rfmapping-spikeinterface-waveforms",
        "schema_version": 4,
        "generated_at_utc": "2026-08-25T00:00:00+00:00",
        "session": {"name": "260630_3", "probe": "A"},
        "recording": {
            "sampling_frequency_hz": 30_000.0,
            "num_frames": 1_800_000,
            "duration_minutes": 1.0,
        },
        "units": {"scope": "good", "count": len(unit_ids)},
        "waveform": {
            "selection_method": "uniform",
            "max_spikes_per_unit": 500,
            "seed": 0,
            "pre_ms": 0.5,
            "post_ms": 0.25,
            "nbefore": 2,
            "num_samples": len(_WAVEFORM_TIMES_MS),
        },
        "files": {"units": "units.csv", "spike_positions": None},
    }
    (artifact / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    _write_csv_rows(
        artifact / "channels.csv",
        (
            "channel_index",
            "channel_id",
            "raw_channel_index",
            "x_um",
            "y_um",
            "shank_id",
        ),
        list(_WAVEFORM_CHANNELS),
    )
    _write_csv_rows(
        artifact / "waveform_time.csv",
        ("sample_index", "sample_offset", "time_ms"),
        [
            (sample_index, sample_index - 2, time_ms)
            for sample_index, time_ms in enumerate(_WAVEFORM_TIMES_MS)
        ],
    )

    unit_rows: list[tuple[object, ...]] = []
    template_header = (
        "sample_index",
        *(
            f"chidx_{channel_index:03d}_uv"
            for channel_index in range(len(_WAVEFORM_CHANNELS))
        ),
    )
    for unit_index, unit_id in enumerate(unit_ids):
        unit_dir_name = f"Unit{unit_id}"
        unit_dir = artifact / unit_dir_name
        unit_dir.mkdir()
        unit_scale = float(unit_index + 1)
        with gzip.open(
            unit_dir / "template_uv.csv.gz",
            "wt",
            encoding="utf-8",
            newline="",
        ) as handle:
            writer = csv.writer(handle)
            writer.writerow(template_header)
            for sample_index in range(len(_WAVEFORM_TIMES_MS)):
                writer.writerow(
                    (
                        sample_index,
                        *(
                            unit_scale * (sample_index + 1) * (channel_index + 1)
                            for channel_index in range(len(_WAVEFORM_CHANNELS))
                        ),
                    )
                )
        unit_rows.append(
            (
                unit_index,
                unit_id,
                "good",
                1000 + unit_index,
                500,
                90.0,
                2,
                102,
                0.0,
                60.0,
                40.0 * unit_scale,
                unit_dir_name,
            )
        )
    _write_csv_rows(
        artifact / "units.csv",
        (
            "unit_index",
            "unit_id",
            "quality",
            "total_spike_count",
            "selected_spike_count",
            "time_coverage_percent",
            "best_channel_index",
            "best_channel_id",
            "best_channel_x_um",
            "best_channel_y_um",
            "max_ptp_uv",
            "unit_data_dir",
        ),
        unit_rows,
    )
    return rf_path, artifact


def _snapshot(
    *,
    timeline_polar: bool = False,
    waveform_channel_mode: str = "same_x_column",
) -> FigureViewerSnapshot:
    return FigureViewerSnapshot(
        value_mode=VALUE_MODE_COUNT,
        rf_source_start=1,
        rf_source_end=2,
        time_groups=((0, 0), (1, 1), (2, 2), (3, 3)),
        x_groups=((0, 0), (1, 1), (2, 2)),
        y_groups=((0, 0), (1, 1)),
        smooth_radius=0,
        palette="Viridis",
        polar_radius=POLAR_RADIUS_MODES[0],
        timeline_polar=timeline_polar,
        selected_cell=(0, 0, 1, 1),
        total_degrees=36.0,
        timeline_range_start=1,
        timeline_range_end=2,
        timeline_active_bin=2,
        waveform_channel_mode=waveform_channel_mode,
    )


@pytest.mark.parametrize("bin_seconds", [0.001, 0.125])
def test_smoothed_equal_delay_peaks_use_first_interval_in_viewer_and_export(
    tmp_path: Path, bin_seconds: float,
) -> None:
    data = RFMappingData(_write_dataset(
        tmp_path,
        unitsSpikeCounts=[[[[1, 1, 1], [2, 2, 2]]]],
        unitsSpikeCountsSize=[1, 1, 2, 3], unitPool=[41],
        timeBinEdges=[i * bin_seconds for i in range(4)],
        occupancyTimeSec=[[1, 1]],
    ))
    snapshot = replace(
        _snapshot(), x_groups=((0, 0), (1, 1)), y_groups=((0, 0),),
        time_groups=((0, 0), (1, 1), (2, 2)), smooth_radius=1,
    )
    viewer = SimpleNamespace(
        data=data, _selected_local_unit_index=lambda: 0,
        _x_groups=lambda: list(snapshot.x_groups),
        _display_y_groups=lambda: list(snapshot.y_groups),
        _time_groups=lambda: snapshot.time_groups,
        _smooth_radius=lambda: snapshot.smooth_radius,
    )
    live_delay, _, _, _ = rfmapping_gui.RFMViewer._grouped_temporal_metric_matrices(viewer)
    expected = [[bin_seconds * 500, bin_seconds * 500]]
    assert live_delay == expected
    provider = GUIFigureDataProvider(data, snapshot)
    for kind in (PlotKind.DELAY_CARTESIAN, PlotKind.DELAY_POLAR):
        assert provider(41, PlotSpec(kind)).data == expected


@pytest.mark.parametrize("kind", [PlotKind.RGB_CARTESIAN, PlotKind.RGB_POLAR])
def test_rgb_export_preserves_gui_zero_and_missing_cells(tmp_path: Path, kind: PlotKind) -> None:
    data = RFMappingData(_write_dataset(
        tmp_path, occupancyTimeSec=[[1, 0]],
        unitsSpikeCounts=[[[[0, 0], [0, 0]]], [[[0, 0], [0, 0]]]],
    ))
    snapshot = replace(
        _snapshot(), x_groups=((0, 0), (1, 1)), y_groups=((0, 0),),
        time_groups=((0, 0), (1, 1)),
    )
    spec = GUIFigureDataProvider(data, snapshot)(41, PlotSpec(kind))
    assert spec.data == [[(0, 0, 0), None]]
    assert spec.options["rgb_bytes"] is True
    assert spec.options["missing_color"] == "#e6e8eb"
    assert spec.options["hatch_missing"] is True


@pytest.mark.parametrize("value_mode,positive", [(VALUE_MODE_COUNT, 4.0), (constants_module.VALUE_MODE_RATE, 5.0)])
def test_rf_window_difference_preserves_signed_values_and_zero(
    tmp_path: Path, value_mode: str, positive: float,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    original = data.counts.copy()
    snapshot = replace(
        _snapshot(), value_mode=value_mode, rf_source_start=2, rf_source_end=3,
        rf_subtract_source_range=(0, 1),
    )
    provider = GUIFigureDataProvider(data, snapshot)
    expected = [[positive, positive, 0.0], [-positive, 0.0, 0.0]]
    for kind in (PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR):
        spec = provider(17, PlotSpec(kind))
        np.testing.assert_allclose(
            np.asarray(spec.data, dtype=float), np.asarray(expected, dtype=float),
            equal_nan=True, atol=1e-12,
        )
        assert spec.options["subtitle"] == "(100–300 ms) − (-100–100 ms)"
        assert spec.options["palette"] == constants_module.RF_DIFFERENCE_PALETTE
        assert (spec.options["vmin"], spec.options["vmax"]) == pytest.approx((-positive, positive))
        assert spec.options["value_unit"] == ("Δ spikes" if value_mode == VALUE_MODE_COUNT else "Δ Hz")
        assert spec.options["missing_color"] == "#e6e8eb"
    ordinary = GUIFigureDataProvider(data, replace(snapshot, rf_subtract_source_range=None))
    for kind in (PlotKind.TIMELINE_CURRENT, PlotKind.DELAY_CARTESIAN, PlotKind.RGB_CARTESIAN):
        assert provider(17, PlotSpec(kind)) == ordinary(17, PlotSpec(kind))
    metadata = figure_composer_module._figure_snapshot_metadata(data, snapshot)
    assert metadata["rfWindowOperation"] == "A - B"
    assert metadata["rfNegativeDifference"] == "preserved"
    assert metadata["rfPalette"] == constants_module.RF_DIFFERENCE_PALETTE
    assert metadata["rfTimeRangeMs"] == [100.0, 300.0]
    assert metadata["rfSubtractTimeRangeMs"] == [-100.0, 100.0]
    np.testing.assert_array_equal(data.counts, original)


@pytest.mark.parametrize("value_mode,expected", [(VALUE_MODE_COUNT, 4.0 / 6.0), (constants_module.VALUE_MODE_RATE, 4.0 / (24 * 0.2))])
def test_rf_window_difference_pools_both_windows_before_subtraction(
    tmp_path: Path, value_mode: str, expected: float,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    snapshot = replace(
        _snapshot(), value_mode=value_mode, rf_source_start=2, rf_source_end=3,
        rf_subtract_source_range=(0, 1), x_groups=((0, 2),), y_groups=((0, 1),),
    )
    spec = GUIFigureDataProvider(data, snapshot)(17, PlotSpec(PlotKind.RF_CARTESIAN))
    assert spec.data[0][0] == pytest.approx(expected)


def test_rf_window_difference_preserves_missing_occupancy(tmp_path: Path) -> None:
    path = _write_fixture(tmp_path)
    payload = json.loads(path.read_text())
    payload["occupancyTimeSec"][0][0] = 0.0
    for unit in payload["unitsSpikeCounts"]:
        unit[0][0] = [0, 0, 0, 0]
    path.write_text(json.dumps(payload))
    data = RFMappingData(path)
    snapshot = replace(
        _snapshot(), rf_source_start=2, rf_source_end=3,
        rf_subtract_source_range=(0, 1),
    )
    assert GUIFigureDataProvider(data, snapshot)._rf_matrix(0, polar=False) == [
        [None, 4.0, 0.0], [-4.0, 0.0, 0.0],
    ]


def test_gui_provider_prepares_every_registered_view_without_mutating_rf_data(
    tmp_path: Path,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    original = data.rf_map_by_unit_id(42).spike_counts.copy()
    provider = GUIFigureDataProvider(data, _snapshot(timeline_polar=True))

    prepared = {
        kind: provider(42, PlotSpec(kind))
        for kind in PlotKind
    }

    assert prepared[PlotKind.RF_CARTESIAN].data == [[2.0, 1.0, 2.0], [2.0, 7.0, 3.0]]
    assert len(prepared[PlotKind.RF_POLAR].data) == 2
    assert len(prepared[PlotKind.DELAY_CARTESIAN].data) == 2
    assert len(prepared[PlotKind.RGB_CARTESIAN].data) == 2
    # The GUI's RGB response channel uses the full timeline, independently of
    # the RF tab's selected 0--200 ms range: 5 / 14 maps to red=91 here.
    assert prepared[PlotKind.RGB_CARTESIAN].data[0][1][0] == 91

    timeline = prepared[PlotKind.TIMELINE_CURRENT]
    assert timeline.options["polar"] is True
    assert len(timeline.data["times"]) == 4
    assert len(timeline.data["totals"]) == 4
    assert len(timeline.data["selected"]) == 4
    assert len(timeline.data["frames"]) == 4
    assert timeline.data["selection_start_index"] == 1
    assert timeline.data["selection_end_index"] == 2
    assert timeline.data["active_index"] == 2

    assert "unavailable" in prepared[PlotKind.HD_LINE].data
    assert "unavailable" in prepared[PlotKind.HD_POLAR].data
    assert "unavailable" in prepared[PlotKind.PROBE_LAYOUT].data
    np.testing.assert_array_equal(data.rf_map_by_unit_id(42).spike_counts, original)


def test_gui_provider_discovers_the_snapshot_tuning_session(
    tmp_path: Path,
    monkeypatch,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    calls: list[tuple[Path, int]] = []

    def discover(path: Path, session_index: int) -> None:
        calls.append((Path(path), session_index))
        return None

    monkeypatch.setattr(rf_model_module, "discover_tuning_curve_path", discover)
    GUIFigureDataProvider(
        data,
        replace(_snapshot(), tuning_curve_session=4),
    )

    assert calls == [(data.path, 4)]


def test_gui_provider_and_shared_renderer_render_all_views_on_one_live_page(
    tmp_path: Path,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    provider = GUIFigureDataProvider(data, _snapshot())
    page = ExportPage("Every view", tuple(PlotSpec(kind) for kind in PlotKind))
    plan = ExportPlan(
        FigureFormat.PDF,
        (17, 42),
        (page,),
        tmp_path / "unused-live-preview.pdf",
    )

    image = render_live_preview(plan, 17, 0, data_provider=provider)

    assert image.mode == "RGB"
    assert image.width > 1000
    assert image.height > 700
    assert image.getbbox() is not None
    assert not (tmp_path / "unused-live-preview.pdf").exists()


def test_gui_provider_returns_explicit_placeholder_for_missing_unit(
    tmp_path: Path,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    provider = GUIFigureDataProvider(data, _snapshot())

    result = provider(999, PlotSpec(PlotKind.RF_CARTESIAN))

    assert result.data == {
        "unavailable": "Unit 999 is unavailable in this RF dataset."
    }


def test_gui_provider_waveform_available_and_unavailable_are_unit_scoped(
    tmp_path: Path,
) -> None:
    rf_path, _artifact = _write_waveform_fixture(tmp_path, unit_ids=(17,))
    provider = GUIFigureDataProvider(RFMappingData(rf_path), _snapshot())

    available = provider(17, PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE))

    assert available.data["unit_id"] == 17
    assert available.data["channel_mode"] == "same_x_column"
    assert np.asarray(available.data["matrix"]).shape == (5, 4)
    assert available.data["channel_labels"] == (
        "ch 100 · x 0 y 120 · s0",
        "ch 101 · x 0 y 90 · s0",
        "ch 102 · x 0 y 60 · s0",
        "ch 103 · x 0 y 30 · s0",
        "ch 104 · x 0 y 0 · s0",
    )
    assert available.data["best_channel_row"] == 2
    assert available.data["amplitude_limit_uv"] == pytest.approx(17.5)
    assert available.options["palette"] == "rdbu_r"
    assert available.options["value_unit"] == "µV"
    assert available.options["show_colorbar"] is True
    assert available.options["vmin"] == pytest.approx(-17.5)
    assert available.options["vmax"] == pytest.approx(17.5)

    missing_unit = provider(42, PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE))
    assert missing_unit.data == {
        "unavailable": "Waveform is unavailable for RF unit 42."
    }

    no_waveform_root = tmp_path / "without-waveform"
    no_waveform_root.mkdir()
    no_waveform_provider = GUIFigureDataProvider(
        RFMappingData(_write_fixture(no_waveform_root)),
        _snapshot(),
    )
    no_waveform = no_waveform_provider(
        17, PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE)
    )
    assert no_waveform.data == {
        "unavailable": "No companion waveform artifact was found for this RF dataset."
    }


def test_gui_provider_freezes_waveform_channel_mode_with_snapshot(
    tmp_path: Path,
) -> None:
    rf_path, _artifact = _write_waveform_fixture(tmp_path)
    data = RFMappingData(rf_path)
    captured_snapshot = _snapshot(waveform_channel_mode="same_x_column")
    provider = GUIFigureDataProvider(data, captured_snapshot)

    # Replacing the caller's current settings after the composer opens must not
    # alter the provider bound to its immutable FigureViewerSnapshot.
    current_snapshot = replace(
        captured_snapshot, waveform_channel_mode="same_shank"
    )
    frozen = provider(17, PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE)).data
    current = GUIFigureDataProvider(data, current_snapshot)(
        17, PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE)
    ).data

    assert provider.snapshot is captured_snapshot
    assert frozen["channel_mode"] == "same_x_column"
    assert current["channel_mode"] == "same_shank"
    assert frozen["channel_labels"] != current["channel_labels"]
    assert tuple(label.split(" ·", 1)[0] for label in frozen["channel_labels"]) == (
        "ch 100",
        "ch 101",
        "ch 102",
        "ch 103",
        "ch 104",
    )
    assert tuple(label.split(" ·", 1)[0] for label in current["channel_labels"]) == (
        "ch 100",
        "ch 101",
        "ch 105",
        "ch 102",
        "ch 103",
    )


def test_gui_provider_renders_discovered_probe_geometry_from_frozen_session(
    tmp_path: Path,
) -> None:
    rf_path, positions_path = _write_probe_fixture(tmp_path)
    data = RFMappingData(rf_path)
    provider = GUIFigureDataProvider(data, _snapshot())

    # Companion files are captured when the non-modal composer provider is
    # created; later changes on disk cannot alter its preview/export recipe.
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n0,999,999.0,999.0\n",
        encoding="utf-8",
    )
    result = provider(42, PlotSpec(PlotKind.PROBE_LAYOUT))

    assert result.title == "ProbeA layout"
    assert result.data == {
        "points": [
            {"x": 0.0, "y": 0.0, "label": "", "color": "#94a3b8"},
            {"x": 20.0, "y": 20.0, "label": "", "color": "#94a3b8"},
            {"x": 15.0, "y": 240.0, "label": "42", "color": "#dc2626"},
        ]
    }

    page = ExportPage("Probe", (PlotSpec(PlotKind.PROBE_LAYOUT),))
    plan = ExportPlan(
        FigureFormat.PDF,
        (42,),
        (page,),
        tmp_path / "unused-probe-preview.pdf",
    )
    image = render_live_preview(plan, 42, 0, data_provider=provider)
    assert image.getbbox() is not None
    assert not (tmp_path / "unused-probe-preview.pdf").exists()


def test_multi_unit_probe_pages_each_contain_only_their_current_unit_marker(
    tmp_path: Path,
) -> None:
    rf_path, _positions_path = _write_probe_fixture(tmp_path)
    provider = GUIFigureDataProvider(RFMappingData(rf_path), _snapshot())

    page_markers: dict[int, list[dict[str, object]]] = {}
    for unit_id in (17, 42):
        payload = provider(unit_id, PlotSpec(PlotKind.PROBE_LAYOUT)).data
        page_markers[unit_id] = [
            point
            for point in payload["points"]
            if point["label"]
        ]

    assert page_markers == {
        17: [{"x": 7.5, "y": 120.0, "label": "17", "color": "#dc2626"}],
        42: [{"x": 15.0, "y": 240.0, "label": "42", "color": "#dc2626"}],
    }


def test_probe_discovery_stops_at_recording_data_boundary(
    tmp_path: Path,
) -> None:
    date_root = tmp_path / "260630"
    rf_parent = (
        date_root
        / "260630_3"
        / "data"
        / "rfmapping"
        / "good"
        / "-100_400_1ms"
        / "ProbeA"
    )
    rf_parent.mkdir(parents=True)
    rf_path = _write_fixture(rf_parent)

    # This is a plausible legacy file belonging to another recording below
    # the same date directory.  An upward filesystem walk used to bind it to
    # the 260630_3 RF payload.
    unrelated = date_root / "positions.csv"
    unrelated.write_text(
        "unit_index,unit_id,x_um,y_um\n0,17,999.0,999.0\n",
        encoding="utf-8",
    )

    assert companions_module.discover_probe_geometry_paths(rf_path) is None
    data = RFMappingData(rf_path)
    assert data.probe_geometry() is None
    assert data.probe_geometry_error is None


def test_probe_discovery_keeps_adjacent_legacy_layout(
    tmp_path: Path,
) -> None:
    rf_parent = tmp_path / "legacy-export" / "ProbeA"
    rf_parent.mkdir(parents=True)
    rf_path = _write_fixture(rf_parent)
    positions_path = rf_parent / "positions.csv"
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n0,17,7.5,120.0\n",
        encoding="utf-8",
    )

    discovered = companions_module.discover_probe_geometry_paths(rf_path)

    assert discovered == ("ProbeA", positions_path.resolve(), None)
    geometry = RFMappingData(rf_path).probe_geometry()
    assert geometry is not None
    assert tuple(unit.unit_id for unit in geometry.units) == (17,)


def test_probe_discovery_keeps_bounded_data_layout_without_session_name(
    tmp_path: Path,
) -> None:
    data_root = tmp_path / "fixture" / "data"
    rf_parent = data_root / "rfmapping" / "good" / "ProbeA"
    rf_parent.mkdir(parents=True)
    rf_path = _write_fixture(rf_parent)
    positions_path = data_root / "spike_position" / "ProbeA" / "positions.csv"
    positions_path.parent.mkdir(parents=True)
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n0,17,7.5,120.0\n",
        encoding="utf-8",
    )

    discovered = companions_module.discover_probe_geometry_paths(rf_path)

    assert discovered == ("ProbeA", positions_path.resolve(), None)
    geometry = RFMappingData(rf_path).probe_geometry()
    assert geometry is not None
    assert tuple(unit.unit_id for unit in geometry.units) == (17,)


def test_probe_geometry_rejects_positions_without_rf_unit_overlap(
    tmp_path: Path,
) -> None:
    rf_path, positions_path = _write_probe_fixture(tmp_path)
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n0,999,7.5,120.0\n",
        encoding="utf-8",
    )

    data = RFMappingData(rf_path)

    assert data.probe_geometry() is None
    assert data.probe_geometry_error is not None
    assert "no unit IDs" in data.probe_geometry_error
    payload = GUIFigureDataProvider(data, _snapshot())(
        42,
        PlotSpec(PlotKind.PROBE_LAYOUT),
    ).data
    assert "unavailable" in payload
    assert "no unit IDs" in payload["unavailable"]


def test_probe_payload_filters_non_rf_units_and_requires_selected_unit(
    tmp_path: Path,
) -> None:
    rf_path, positions_path = _write_probe_fixture(tmp_path)
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n"
        "0,17,7.5,120.0\n"
        "1,999,999.0,999.0\n",
        encoding="utf-8",
    )
    provider = GUIFigureDataProvider(RFMappingData(rf_path), _snapshot())

    available = provider(17, PlotSpec(PlotKind.PROBE_LAYOUT)).data
    labels = [point["label"] for point in available["points"] if point["label"]]
    assert labels == ["17"]

    missing = provider(42, PlotSpec(PlotKind.PROBE_LAYOUT)).data
    assert missing == {
        "unavailable": (
            "Probe position is unavailable for RF unit 42; "
            "the selected unit is absent from positions.csv."
        )
    }


def test_probe_nan_position_keeps_unit_channels_and_export_annotation(
    tmp_path: Path,
) -> None:
    rf_path, positions_path = _write_probe_fixture(tmp_path)
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n"
        "0,17,7.5,120.0\n"
        "1,42,nan,nan\n",
        encoding="utf-8",
    )
    data = RFMappingData(rf_path)
    geometry = data.probe_geometry()

    assert geometry is not None
    assert tuple(unit.unit_id for unit in geometry.units) == (17, 42)
    assert geometry.units_by_id[42].x_um is None
    assert geometry.units_by_id[42].y_um is None
    region = companions_module.SpatialRegion.from_corners(-1000, -1000, 1000, 1000)
    assert geometry.unit_ids_in_region(region, [17, 42]) == [17]

    payload = GUIFigureDataProvider(data, _snapshot())(
        42,
        PlotSpec(PlotKind.PROBE_LAYOUT),
    ).data
    assert payload["missingPosition"] is True
    assert payload["points"] == [
        {"x": 0.0, "y": 0.0, "label": "", "color": "#94a3b8"},
        {"x": 20.0, "y": 20.0, "label": "", "color": "#94a3b8"},
    ]


def test_probe_nan_position_exports_without_channel_background(
    tmp_path: Path,
) -> None:
    rf_path, positions_path = _write_probe_fixture(tmp_path)
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n"
        "0,42,nan,nan\n",
        encoding="utf-8",
    )
    channels_path = (
        positions_path.parents[2] / "waveform" / "ProbeA" / "channels.csv"
    )
    channels_path.unlink()

    payload = GUIFigureDataProvider(RFMappingData(rf_path), _snapshot())(
        42,
        PlotSpec(PlotKind.PROBE_LAYOUT),
    ).data

    assert payload == {"points": [], "missingPosition": True}


@pytest.mark.parametrize(
    ("x_value", "y_value"),
    (("nan", "20"), ("10", "nan"), ("inf", "inf"), ("bad", "bad")),
)
def test_probe_rejects_malformed_missing_coordinate_pairs(
    tmp_path: Path,
    x_value: str,
    y_value: str,
) -> None:
    rf_path, positions_path = _write_probe_fixture(tmp_path)
    positions_path.write_text(
        "unit_index,unit_id,x_um,y_um\n"
        f"0,17,{x_value},{y_value}\n",
        encoding="utf-8",
    )

    data = RFMappingData(rf_path)

    assert data.probe_geometry() is None
    assert data.probe_geometry_error is not None
    assert "positions.csv value on row 2" in data.probe_geometry_error


def test_figure_composer_unit_ids_and_name_stay_bound_to_frozen_session(
    tmp_path: Path,
) -> None:
    frozen_data = RFMappingData(_write_fixture(tmp_path))
    composer = SimpleNamespace(
        data=frozen_data,
        unit_ids=(17, 42),
        _selected_unit_indices={1},
        # A parent viewer can move to another JSON while the non-modal composer
        # remains open; these live IDs must never leak into the frozen recipe.
        viewer=SimpleNamespace(data=SimpleNamespace(rf_maps=[SimpleNamespace(unit_id=999)])),
    )

    selected = FigureExportWindow._selected_unit_ids(composer)
    basename = FigureExportWindow._default_base_name(composer)

    assert selected == (42,)
    assert basename == "unitsSpikeCounts_fixture_figures"


def test_figure_composer_unit_clicks_match_finder_selection_semantics() -> None:
    selected, anchor = composer_unit_selection_after_click((), 2, None, 7)
    assert selected == (2,)
    assert anchor == 2

    selected, anchor = composer_unit_selection_after_click(
        selected,
        5,
        anchor,
        7,
        command=True,
    )
    assert selected == (2, 5)
    assert anchor == 5

    selected, anchor = composer_unit_selection_after_click(
        selected,
        2,
        anchor,
        7,
        command=True,
    )
    assert selected == (5,)
    assert anchor == 2

    selected, anchor = composer_unit_selection_after_click(selected, 1, anchor, 7)
    assert selected == (1,)
    assert anchor == 1

    selected, anchor = composer_unit_selection_after_click(
        selected,
        4,
        anchor,
        7,
        shift=True,
    )
    assert selected == (1, 2, 3, 4)
    assert anchor == 1

    selected, anchor = composer_unit_selection_after_click(
        selected,
        6,
        anchor,
        7,
        command=True,
        shift=True,
    )
    assert selected == (1, 2, 3, 4, 5, 6)
    assert anchor == 1


def test_figure_composer_checkbox_hitbox_toggles_without_replacing_selection() -> None:
    assert composer_unit_checkbox_hit(8, 8, 24) is True
    assert composer_unit_checkbox_hit(31, 8, 24) is True
    assert composer_unit_checkbox_hit(32, 8, 24) is False
    assert composer_unit_checkbox_hit(80, 8, 24) is False

    selected, anchor = composer_unit_selection_after_click((), 2, None, 7)
    assert selected == (2,)

    # A no-modifier click inside the checkbox hitbox is routed as an additive
    # toggle by FigureExportWindow._on_unit_list_click.
    checkbox_toggle = composer_unit_checkbox_hit(12, 8, 24)
    selected, anchor = composer_unit_selection_after_click(
        selected,
        5,
        anchor,
        7,
        command=checkbox_toggle,
    )
    assert selected == (2, 5)
    assert anchor == 5

    selected, anchor = composer_unit_selection_after_click(
        selected,
        2,
        anchor,
        7,
        command=checkbox_toggle,
    )
    assert selected == (5,)
    assert anchor == 2

    # The same physical click in the row text area remains an ordinary
    # replace-selection click.
    row_toggle = composer_unit_checkbox_hit(80, 8, 24)
    selected, anchor = composer_unit_selection_after_click(
        selected,
        1,
        anchor,
        7,
        command=row_toggle,
    )
    assert selected == (1,)
    assert anchor == 1


def test_figure_composer_selected_units_always_follow_json_unit_pool_order() -> None:
    composer = SimpleNamespace(
        unit_ids=(90, 4, 77, 2),
        _selected_unit_indices={3, 0, 2},
    )

    assert FigureExportWindow._selected_unit_ids(composer) == (90, 77, 2)


def test_figure_composer_reorders_page_templates() -> None:
    calls: list[object] = []
    composer = SimpleNamespace(
        pages=[{"name": "First"}, {"name": "Second"}, {"name": "Third"}],
        _selected_page_index=lambda: 1,
        _refresh_pages=lambda *, select: calls.append(("pages", select)),
        _refresh_current_plots=lambda: calls.append("plots"),
        _schedule_preview=lambda: calls.append("preview"),
    )

    FigureExportWindow._move_page(composer, -1)

    assert [page["name"] for page in composer.pages] == ["Second", "First", "Third"]
    assert calls == [("pages", 0), "plots", "preview"]


def test_hd_lazy_load_is_published_atomically_across_preview_and_export_threads(
    tmp_path: Path,
    monkeypatch,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    started = threading.Event()
    release = threading.Event()
    sentinel = object()
    load_calls = 0
    (tmp_path / "tuning_curves.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(
        rf_model_module,
        "discover_hd_tuning_path",
        lambda _rf_path: tmp_path / "tuning_curves.json",
    )

    def blocking_load(_path):
        nonlocal load_calls
        load_calls += 1
        started.set()
        assert release.wait(timeout=2.0)
        return sentinel

    monkeypatch.setattr(rf_model_module, "load_hd_tuning", blocking_load)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(data.hd_tuning)
        assert started.wait(timeout=1.0)
        second = executor.submit(data.hd_tuning)
        # The second caller must wait for the complete result instead of seeing
        # checked=True with a still-empty tuning object.
        assert not second.done()
        release.set()
        assert first.result(timeout=1.0) is sentinel
        assert second.result(timeout=1.0) is sentinel

    assert load_calls == 1


def test_frozen_file_hash_rejects_changed_source(tmp_path: Path) -> None:
    source = tmp_path / "source.json"
    source.write_text("original", encoding="utf-8")
    identity = export_inputs_module.FrozenFileIdentity.capture(source)
    assert export_inputs_module._hash_frozen_file(identity) == __import__("hashlib").sha256(b"original").hexdigest()

    source.write_text("modified after load", encoding="utf-8")
    with np.testing.assert_raises_regex(RuntimeError, "changed after it was loaded"):
        export_inputs_module._hash_frozen_file(identity)


@pytest.mark.parametrize(
    "contents",
    (
        b"header\r\nrow\r\nend\r\n",
        b"header\x1atail after the DOS end-of-file marker\r\n",
        bytes(range(256)) * 8193 + b"\r\nfinal chunk\x1afinal byte",
    ),
    ids=("crlf", "ctrl-z", "multiple-binary-chunks"),
)
def test_frozen_file_hash_preserves_every_source_byte(tmp_path: Path, contents: bytes) -> None:
    source = tmp_path / "scientific-input.bin"
    source.write_bytes(contents)
    identity = export_inputs_module.FrozenFileIdentity.capture(source)

    digest = export_inputs_module._hash_frozen_file(identity)

    assert digest == hashlib.sha256(source.read_bytes()).hexdigest()
    assert identity.metadata(digest)["sizeBytes"] == len(contents)
    assert digest != hashlib.sha256(contents.split(b"\x1a")[0].replace(b"\r\n", b"\n")).hexdigest()


def test_frozen_file_hash_keeps_windows_path_and_handle_domains_separate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.json"
    source.write_bytes(b"scientific input")
    real_fstat = rfmapping_gui.os.fstat

    def handle_domain_stat(descriptor: int) -> SimpleNamespace:
        result = real_fstat(descriptor)
        return SimpleNamespace(
            st_dev=result.st_dev + 1000,
            st_ino=result.st_ino + 1000,
            st_mode=result.st_mode,
            st_size=result.st_size,
            st_mtime_ns=result.st_mtime_ns + 100,
            st_ctime_ns=result.st_ctime_ns + 100,
        )

    monkeypatch.setattr(rfmapping_gui.os, "fstat", handle_domain_stat)
    identity = export_inputs_module.FrozenFileIdentity.capture(source)

    assert identity.handle_device != identity.device
    assert export_inputs_module._hash_frozen_file(identity) == hashlib.sha256(
        b"scientific input"
    ).hexdigest()


def test_gui_shared_rf_scale_is_selection_scoped_and_frozen_in_plot_options(
    tmp_path: Path,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    provider = GUIFigureDataProvider(data, _snapshot())
    scale_one = provider.shared_rf_bounds((17,))
    scale_both = provider.shared_rf_bounds((17, 42))
    assert scale_one == (0.0, 5.0)
    assert scale_both == (0.0, 7.0)

    composer = SimpleNamespace(
        pages=[{"name": "RF", "plots": [PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR]}],
        snapshot=_snapshot(),
        data=data,
    )
    raw = FigureExportWindow._export_pages(composer)
    resolved = resolve_pages(data, composer.snapshot, raw, scale_both)
    assert all(plot.options["vmin"] == 0.0 for plot in resolved[0].plots)
    assert all(plot.options["vmax"] == 7.0 for plot in resolved[0].plots)
    assert all(plot.options["value_unit"] == "spikes" for plot in resolved[0].plots)


@pytest.mark.parametrize(
    "palette,counts,expected",
    [
        ("Viridis", [5, 10], (0.0, 10.0)),
        ("Gray", [5, 10], (5.0, 10.0)),
        ("Viridis", [0, 0], (0.0, 1.0)),
        ("Gray", [5, 5], (5.0, 5.0)),
    ],
)
def test_shared_rf_export_scale_matches_live_palette_baseline(
    tmp_path: Path, palette: str, counts: list[int], expected: tuple[float, float],
) -> None:
    data = RFMappingData(_write_dataset(
        tmp_path, unitsSpikeCounts=[[[[counts[0], 0], [counts[1], 0]]]],
        unitsSpikeCountsSize=[1, 1, 2, 2], unitPool=[41],
    ))
    snapshot = replace(
        _snapshot(), palette=palette, rf_source_start=0, rf_source_end=0,
        x_groups=((0, 0), (1, 1)), y_groups=((0, 0),),
        time_groups=((0, 0), (1, 1)),
    )
    assert GUIFigureDataProvider(data, snapshot).shared_rf_bounds((41,)) == expected


def test_gui_shared_rf_scale_and_cartesian_polar_plots_reuse_derived_matrices(
    tmp_path: Path,
    monkeypatch,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    provider = GUIFigureDataProvider(data, _snapshot())
    real_frames = data.spatial_group_response_frames
    calls = 0

    def tracked_frames(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_frames(*args, **kwargs)

    monkeypatch.setattr(data, "spatial_group_response_frames", tracked_frames)
    provider.shared_rf_bounds((17, 42))
    provider(17, PlotSpec(PlotKind.RF_CARTESIAN))
    provider(17, PlotSpec(PlotKind.RF_POLAR))

    assert calls == 2


def test_gui_shared_waveform_scale_is_selection_scoped_and_resolved_in_options(
    tmp_path: Path,
) -> None:
    rf_path, _artifact = _write_waveform_fixture(tmp_path)
    data = RFMappingData(rf_path)
    snapshot = _snapshot(waveform_channel_mode="same_shank")
    provider = GUIFigureDataProvider(data, snapshot)

    limit_one = provider.shared_waveform_amplitude_limit((17,))
    limit_both = provider.shared_waveform_amplitude_limit((17, 42))

    assert limit_one == pytest.approx(17.5)
    assert limit_both == pytest.approx(35.0)

    composer = SimpleNamespace(
        pages=[
            {
                "name": "Waveform",
                "plots": [PlotKind.WAVEFORM_LOCAL_AVERAGE],
            }
        ],
        snapshot=snapshot,
        data=data,
    )
    raw = FigureExportWindow._export_pages(composer)
    resolved = resolve_pages(data, snapshot, raw, shared_waveform_limit=limit_both)
    resolved_plot = resolved[0].plots[0]

    assert resolved_plot.title == "Local average waveform"
    assert resolved_plot.options["palette"] == "rdbu_r"
    assert resolved_plot.options["value_unit"] == "µV"
    assert resolved_plot.options["show_axes"] is True
    assert resolved_plot.options["show_colorbar"] is True
    assert resolved_plot.options["vmin"] == pytest.approx(-35.0)
    assert resolved_plot.options["vmax"] == pytest.approx(35.0)
    assert "subtitle" not in resolved_plot.options

    shared_provider = GUIFigureDataProvider(
        data,
        snapshot,
        shared_waveform_limit=limit_both,
    )
    prepared = shared_provider(
        17, PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE)
    )
    assert prepared.data["amplitude_limit_uv"] == pytest.approx(17.5)
    assert prepared.options["vmin"] == pytest.approx(-35.0)
    assert prepared.options["vmax"] == pytest.approx(35.0)


def test_polar_export_labels_follow_provider_rows_for_both_radius_modes_and_flip(
    tmp_path: Path,
) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    raw = (ExportPage("Polar", (PlotSpec(PlotKind.RF_POLAR),)),)
    base_snapshot = _snapshot()

    for flip_y in (False, True):
        y_groups = base_snapshot.y_groups
        if flip_y:
            y_groups = tuple(reversed(y_groups))
        for radius_mode in POLAR_RADIUS_MODES:
            snapshot = replace(
                base_snapshot,
                y_groups=y_groups,
                polar_radius=radius_mode,
            )
            resolved = resolve_pages(data, snapshot, raw)
            resolved_plot = resolved[0].plots[0]
            provider = GUIFigureDataProvider(data, snapshot)
            cartesian = provider(17, PlotSpec(PlotKind.RF_CARTESIAN))
            polar = provider(17, resolved_plot)

            if radius_mode == POLAR_RADIUS_MODES[0]:
                row_indices = sorted(
                    range(len(y_groups)),
                    key=lambda index: y_groups[index][0],
                )
            else:
                row_indices = list(range(len(y_groups) - 1, -1, -1))
            expected_y_values = [
                (data.y_positions[y_groups[index][0]] + data.y_positions[y_groups[index][1]])
                / 2.0
                for index in row_indices
            ]

            assert resolved_plot.options["y_values"] == tuple(expected_y_values)
            assert polar.data == [cartesian.data[index] for index in row_indices]


def test_freeze_context_revalidates_cached_source(tmp_path: Path) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    snapshot = _snapshot()
    composer = SimpleNamespace(
        data=data,
        snapshot=snapshot,
        _provider_lock=threading.Lock(),
        _base_data_provider=None,
        _provenance_metadata=None,
        _context_cache={},
        pages=[{"name": "RF", "plots": [PlotKind.RF_CARTESIAN]}],
        _recipe_key=lambda unit_ids, pages: (unit_ids, tuple(p.name for p in pages)),
    )
    composer._verify_export_inputs = lambda: FigureExportWindow._verify_export_inputs(composer)
    composer._export_pages = lambda: FigureExportWindow._export_pages(composer)
    composer._resolved_export_pages = lambda pages, scale: FigureExportWindow._resolved_export_pages(composer, pages, scale)
    raw = composer._export_pages()
    FigureExportWindow._freeze_context(composer, (17,), raw)

    data.path.write_text(data.path.read_text() + " ", encoding="utf-8")
    with np.testing.assert_raises_regex(RuntimeError, "changed after it was loaded"):
        FigureExportWindow._freeze_context(composer, (17,), raw)


def test_freeze_context_captures_waveform_provenance_identities(
    tmp_path: Path,
) -> None:
    rf_path, artifact = _write_waveform_fixture(tmp_path)
    data = RFMappingData(rf_path)
    snapshot = _snapshot(waveform_channel_mode="same_shank")
    composer = SimpleNamespace(
        data=data,
        snapshot=snapshot,
        _provider_lock=threading.Lock(),
        _base_data_provider=None,
        _provenance_metadata=None,
        _context_cache={},
        pages=[
            {
                "name": "Waveform",
                "plots": [PlotKind.WAVEFORM_LOCAL_AVERAGE],
            }
        ],
    )
    composer._recipe_key = lambda unit_ids, pages: FigureExportWindow._recipe_key(
        composer, unit_ids, pages
    )
    composer._verify_export_inputs = lambda: FigureExportWindow._verify_export_inputs(
        composer
    )
    composer._export_pages = lambda: FigureExportWindow._export_pages(composer)
    composer._resolved_export_pages = (
        lambda pages, scale, waveform_limit=None: FigureExportWindow._resolved_export_pages(
            composer,
            pages,
            scale,
            waveform_limit,
        )
    )
    raw = composer._export_pages()

    pages, metadata, frozen_provider = FigureExportWindow._freeze_context(
        composer,
        (17, 42),
        raw,
    )

    expected_paths = {
        artifact / "manifest.json",
        artifact / "channels.csv",
        artifact / "waveform_time.csv",
        artifact / "units.csv",
        artifact / "Unit17" / "template_uv.csv.gz",
        artifact / "Unit42" / "template_uv.csv.gz",
    }
    assert {identity.path for identity in data._waveform_file_identities} == {
        path.resolve() for path in expected_paths
    }
    waveform_companions = [
        companion
        for companion in metadata["companions"]
        if companion["kind"] == "waveform"
    ]
    assert {Path(companion["path"]) for companion in waveform_companions} == {
        path.resolve() for path in expected_paths
    }
    assert all(len(str(companion["sha256"])) == 64 for companion in waveform_companions)
    assert metadata["companionStatus"]["waveform"] == "available"
    assert metadata["snapshot"]["waveformChannelMode"] == "same_shank"
    assert metadata["snapshot"]["tuningCurveSession"] == 1
    assert metadata["sharedWaveformScale"] == {
        "vmin": -35.0,
        "vmax": 35.0,
        "unit": "µV",
        "unitIds": [17, 42],
        "baselineEndMs": -0.25,
        "channelMode": "same_shank",
    }
    assert pages[0].plots[0].options["vmin"] == pytest.approx(-35.0)
    assert pages[0].plots[0].options["vmax"] == pytest.approx(35.0)
    assert frozen_provider.shared_waveform_limit == pytest.approx(35.0)

    changed_template = artifact / "Unit17" / "template_uv.csv.gz"
    changed_template.write_bytes(changed_template.read_bytes() + b"changed")
    with pytest.raises(RuntimeError, match="changed after it was loaded"):
        FigureExportWindow._freeze_context(composer, (17, 42), raw)


def test_active_export_registry_tracks_non_daemon_future_until_completion() -> None:
    root = SimpleNamespace()
    viewer = object()
    release = threading.Event()
    future = export_inputs_module._export_executor(root).submit(lambda: release.wait(timeout=2.0))
    export_inputs_module._register_export_job(root, viewer, future)
    assert export_inputs_module._active_export_jobs(root, viewer) == (future,)
    release.set()
    future.result(timeout=1.0)
    # A completed worker remains active until Tk consumes and reports its result.
    assert export_inputs_module._active_export_jobs(root, viewer) == (future,)
    export_inputs_module._unregister_export_job(root, future)
    assert export_inputs_module._active_export_jobs(root, viewer) == ()
    export_inputs_module._shutdown_export_executor(root)


def test_atomic_csv_detects_destination_created_during_write(tmp_path: Path) -> None:
    destination = tmp_path / "displayed.csv"

    def race() -> None:
        destination.write_text("other writer\n", encoding="utf-8")

    with np.testing.assert_raises_regex(RuntimeError, "destination changed"):
        export_inputs_module._atomic_write_csv(
            destination,
            lambda writer: writer.writerow(["ours"]),
            before_publish=race,
        )
    assert destination.read_text(encoding="utf-8") == "other writer\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


def test_atomic_csv_detects_existing_file_modified_during_write(tmp_path: Path) -> None:
    destination = tmp_path / "displayed.csv"
    destination.write_text("old\n", encoding="utf-8")

    def race() -> None:
        destination.write_text("changed in place with different size\n", encoding="utf-8")

    with np.testing.assert_raises_regex(RuntimeError, "destination changed"):
        export_inputs_module._atomic_write_csv(
            destination,
            lambda writer: writer.writerow(["ours"]),
            before_publish=race,
        )
    assert destination.read_text(encoding="utf-8") == "changed in place with different size\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


def test_atomic_csv_replace_failure_preserves_existing_file(tmp_path: Path, monkeypatch) -> None:
    destination = tmp_path / "displayed.csv"
    destination.write_text("old\n", encoding="utf-8")

    def fail_replace(*_args, **_kwargs) -> None:
        raise OSError("injected replace failure")

    monkeypatch.setattr(rfmapping_gui.os, "replace", fail_replace)
    with np.testing.assert_raises_regex(OSError, "replace failure"):
        export_inputs_module._atomic_write_csv(
            destination, lambda writer: writer.writerow(["new"]),
        )
    assert destination.read_text(encoding="utf-8") == "old\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


def test_atomic_csv_ignores_unsupported_directory_fsync(tmp_path: Path, monkeypatch) -> None:
    destination = tmp_path / "displayed.csv"
    real_fsync = os.fsync

    def selective_fsync(descriptor: int) -> None:
        if __import__("stat").S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(__import__("errno").EINVAL, "directory fsync unsupported")
        real_fsync(descriptor)

    monkeypatch.setattr(rfmapping_gui.os, "fsync", selective_fsync)
    export_inputs_module._atomic_write_csv(
        destination, lambda writer: writer.writerow(["new"]),
    )
    assert destination.read_text(encoding="utf-8") == "new\n"


def test_atomic_csv_accepts_replace_lost_success_reply(tmp_path: Path, monkeypatch) -> None:
    destination = tmp_path / "displayed.csv"
    destination.write_text("old\n", encoding="utf-8")
    real_replace = os.replace

    def replace_then_raise(*args, **kwargs) -> None:
        real_replace(*args, **kwargs)
        raise OSError(__import__("errno").EIO, "lost replace success reply")

    monkeypatch.setattr(rfmapping_gui.os, "replace", replace_then_raise)
    export_inputs_module._atomic_write_csv(
        destination, lambda writer: writer.writerow(["complete new"]),
    )
    assert destination.read_text(encoding="utf-8") == "complete new\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))


@POSIX_CSV_PUBLICATION_ONLY
def test_atomic_csv_reports_post_publish_durability_failure(
    tmp_path: Path,
    monkeypatch,
) -> None:
    destination = tmp_path / "displayed.csv"
    destination.write_text("old\n", encoding="utf-8")
    real_fsync = os.fsync

    def fail_directory_fsync(descriptor: int) -> None:
        if __import__("stat").S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(__import__("errno").EIO, "injected directory fsync failure")
        real_fsync(descriptor)

    monkeypatch.setattr(rfmapping_gui.os, "fsync", fail_directory_fsync)
    with np.testing.assert_raises_regex(
        RuntimeError,
        "atomically published.*durability could not be confirmed",
    ):
        export_inputs_module._atomic_write_csv(
            destination, lambda writer: writer.writerow(["complete new"]),
        )
    assert destination.read_text(encoding="utf-8") == "complete new\n"
    assert not tuple(tmp_path.glob(".displayed.csv.tmp-*"))
