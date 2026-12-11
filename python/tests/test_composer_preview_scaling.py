from __future__ import annotations

import json
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

import rfmapping_viewer.figure_composer as composer_module
from addons.advanced_output.studio import FigureExportWindow
from rfmapping_viewer.constants import RF_DIFFERENCE_PALETTE, VALUE_MODE_RATE
from rfmapping_viewer.figure_composer import GUIFigureDataProvider
from rfmapping_viewer.figure_export import (
    ExportPage, ExportPlan, FigureFormat, PillowFigureRenderer, PlotKind, PlotSpec,
    export_figures, render_live_preview,
)
from rfmapping_viewer.rf_model import RFMappingData
from test_gui_figure_export import _snapshot, _write_fixture, _write_waveform_fixture
from test_rf_dataset import _write_dataset


def _composer(data: RFMappingData) -> SimpleNamespace:
    composer = SimpleNamespace(
        data=data,
        snapshot=_snapshot(),
        _provider_lock=threading.Lock(),
        _preview_provider_lock=threading.Lock(),
        _base_data_provider=None,
        _preview_data_provider=None,
        _provenance_metadata=None,
        _context_cache={},
    )
    composer._recipe_key = lambda units, pages: FigureExportWindow._recipe_key(composer, units, pages)
    composer._verify_export_inputs = lambda: FigureExportWindow._verify_export_inputs(composer)
    composer._resolved_export_pages = lambda pages, scale, waveform=None: FigureExportWindow._resolved_export_pages(
        composer, pages, scale, waveform,
    )
    return composer


@pytest.mark.parametrize("kind", (PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR))
def test_normalized_rf_uses_each_units_maximum_and_preserves_values(tmp_path: Path, kind) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    provider = GUIFigureDataProvider(data, _snapshot(), shared_rf_scale=(0.0, 7.0))
    normalized = PlotSpec(kind, options={"normalize_per_unit": True})
    shared = PlotSpec(kind, options={"normalize_per_unit": False})

    first, second = provider(17, normalized), provider(42, normalized)
    assert (first.options["vmin"], first.options["vmax"]) == (0.0, 5.0)
    assert (second.options["vmin"], second.options["vmax"]) == (0.0, 7.0)
    assert first.data == provider(17, shared).data
    assert provider(17, shared).options["vmax"] == 7.0
    assert first.options["value_unit"] == provider(17, shared).options["value_unit"]


def test_normalized_waveform_uses_local_amplitude(tmp_path: Path) -> None:
    rf_path, _artifact = _write_waveform_fixture(tmp_path)
    provider = GUIFigureDataProvider(RFMappingData(rf_path), _snapshot(), shared_waveform_limit=100.0)
    normalized = PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE, options={"normalize_per_unit": True})
    shared = replace(normalized, options={"normalize_per_unit": False})
    first, second = provider(17, normalized), provider(42, normalized)

    assert first.options["vmax"] == first.data["amplitude_limit_uv"]
    assert second.options["vmax"] == 2 * first.options["vmax"]
    assert first.options["vmin"] == -first.options["vmax"]
    assert provider(17, shared).options["vmax"] == 100.0


def test_sum_retains_explicit_rf_template_style_and_scale(tmp_path: Path) -> None:
    provider = GUIFigureDataProvider(RFMappingData(_write_fixture(tmp_path)), _snapshot(), shared_rf_scale=(0, 7))
    options = {"palette": "Inferno", "value_unit": "spikes/bin", "vmin": 1, "vmax": 10}
    for kind in (PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR):
        actual = provider(17, PlotSpec(kind, options=options)).options
        assert {key: actual[key] for key in options} == options


def test_export_normalization_records_actual_limits_and_keeps_source_verification(tmp_path: Path) -> None:
    composer = _composer(RFMappingData(_write_fixture(tmp_path)))
    normalized = (ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN, options={"normalize_per_unit": True}),)),)
    shared = (ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN, options={"normalize_per_unit": False}),)),)

    pages, metadata, provider = FigureExportWindow._freeze_context(composer, (17, 42), normalized)
    assert metadata["normalization"]["perUnit"] is True
    assert [scale["rf"]["vmax"] for scale in metadata["perUnitScales"]] == [5.0, 7.0]
    assert "sharedRFScale" not in metadata
    assert provider(17, pages[0].plots[0]).options["vmax"] == 5.0
    shared_pages, shared_metadata, shared_provider = FigureExportWindow._freeze_context(composer, (17, 42), shared)
    assert shared_metadata["normalization"]["perUnit"] is False
    assert shared_metadata["sharedRFScale"]["vmax"] == 7.0
    assert shared_provider(17, shared_pages[0].plots[0]).options["vmax"] == 7.0

    composer.data.path.write_text(composer.data.path.read_text() + " ")
    with pytest.raises(RuntimeError, match="changed after it was loaded"):
        FigureExportWindow._freeze_context(composer, (17, 42), normalized)


@pytest.mark.parametrize("per_unit", [False, True])
def test_signed_rf_export_limits_colors_and_provenance(tmp_path: Path, per_unit: bool) -> None:
    data = RFMappingData(_write_dataset(
        tmp_path, unitsSpikeCounts=[[[[4, 1], [2, 2], [2, 1], [0, 0]]],
                                    [[[0, 3], [0, 0], [0, 0], [0, 0]]]],
        unitsSpikeCountsSize=[2, 1, 4, 2], xPositions=[-135, -45, 45, 135], xUnits="deg",
        occupancyTimeSec=[[0.4, 0.4, 0.4, 0]], stimulusPresentationCounts=[[5, 5, 5, 0]],
        timeBinEdges=[-0.2, 0, 0.1],
    ))
    composer = _composer(data)
    composer.snapshot = replace(
        composer.snapshot, value_mode=VALUE_MODE_RATE, rf_source_start=0, rf_source_end=0,
        rf_subtract_source_range=(1, 1), palette="Gray", time_groups=((0, 0), (1, 1)),
        x_groups=tuple((i, i) for i in range(4)), y_groups=((0, 0),), total_degrees=360.0,
    )
    pages = tuple(
        ExportPage(f"{kind.value} {style}", (PlotSpec(kind, options={"normalize_per_unit": per_unit}),),
                   include_details=details)
        for kind in (PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR)
        for style, details in (("Detailed", True), ("Slides", False))
    )
    frozen, metadata, provider = FigureExportWindow._freeze_context(composer, (41, 7), pages)
    if per_unit:
        assert [row["rf"] for row in metadata["perUnitScales"]] == [
            {"vmin": -2, "vmax": 2, "unit": "Hz"}, {"vmin": -6, "vmax": 6, "unit": "Hz"},
        ]
    else:
        assert metadata["sharedRFScale"] == {"vmin": -6, "vmax": 6, "unit": "Hz", "unitIds": [41, 7]}
    destination = tmp_path / "figures"
    plan = ExportPlan(FigureFormat.PNG, (41, 7), frozen, destination, metadata=metadata)
    exported = export_figures(plan, data_provider=provider, renderer=PillowFigureRenderer((640, 480)))
    manifest = json.loads((destination / "manifest.json").read_text())["spec"]
    assert manifest["metadata"] == metadata
    for page_index, page in enumerate(frozen):
        template = page.plots[0]
        assert template.options["palette"] == RF_DIFFERENCE_PALETTE
        assert template.options["value_unit"] == "Δ Hz"
        assert manifest["pages"][page_index]["plots"][0]["options"]["palette"] == RF_DIFFERENCE_PALETTE
        plot = provider(41, template)
        assert plot.data == [[2.0, -2.0, 0.0, None]]
        limit = 2.0 if per_unit else 6.0
        assert (plot.options["vmin"], plot.options["vmax"]) == (-limit, limit)
        if per_unit:
            with Image.open(exported.files[page_index]) as image:
                pixels = {color: count for count, color in image.getcolors(image.width * image.height)}
            for color in [(33, 102, 172), (178, 24, 43), (230, 232, 235), (184, 187, 192)]:
                assert pixels.get(color, 0) > 30


def test_preview_request_uses_current_unit_and_only_current_page() -> None:
    pages = (ExportPage("Current page", (PlotSpec(PlotKind.RF_CARTESIAN),)),)
    requests = []

    def export_pages(*, page_index):
        requests.append(page_index)
        return pages

    composer = SimpleNamespace(
        current_unit_id=42,
        _selected_page_index=lambda: 2,
        _export_pages=export_pages,
        preview_frame=SimpleNamespace(winfo_width=lambda: 800, winfo_height=lambda: 600),
    )
    units, requested_pages, index, _width, _height = FigureExportWindow._preview_request(composer)
    assert units == (42,)
    assert requested_pages is pages
    assert index == 2
    assert requests == [2]


def test_preview_does_not_hash_or_prepare_other_units(tmp_path: Path, monkeypatch) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    composer = _composer(data)
    raw = (ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN, options={"normalize_per_unit": False}),)),)
    prepared_units = []
    original = data.spatial_group_response_frames

    def prepare(unit_index, *args, **kwargs):
        prepared_units.append(data.unit_pool[unit_index])
        return original(unit_index, *args, **kwargs)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Preview must not freeze exports, hash sources, or scan selected units")

    monkeypatch.setattr(data, "spatial_group_response_frames", prepare)
    monkeypatch.setattr(data, "capture_waveform_inputs", forbidden)
    monkeypatch.setattr(composer_module, "_hash_frozen_file", forbidden)
    monkeypatch.setattr(GUIFigureDataProvider, "shared_rf_bounds", forbidden)
    composer._verify_export_inputs = forbidden
    # The independent preview lock also allows an export to freeze in parallel.
    with composer._provider_lock:
        pages, metadata, provider = FigureExportWindow._preview_context(composer, (42,), raw, lambda: False)
    plan = FigureExportWindow._preview_plan(composer, (42,), pages, metadata)
    image = render_live_preview(plan, 42, 0, data_provider=provider)
    image.close()
    assert prepared_units == [42]
    assert provider(42, pages[0].plots[0]).options["normalize_per_unit"] is True
    assert metadata["preview"]["unitId"] == 42


def test_recipe_cache_changes_for_frame_title_and_normalization() -> None:
    first = PlotSpec(PlotKind.RF_CARTESIAN, options={"frame": (0, 0, 2, 2), "normalize_per_unit": True})
    variants = (
        replace(first, title="New title"),
        replace(first, options={**first.options, "normalize_per_unit": False}),
        replace(first, options={**first.options, "frame": (0, 1, 2, 2)}),
    )
    keys = {
        FigureExportWindow._recipe_key(None, (17,), (ExportPage("RF", (plot,)),))
        for plot in (first, *variants)
    }
    assert len(keys) == 4
