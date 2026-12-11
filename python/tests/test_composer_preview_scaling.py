from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

import rfmapping_viewer.figure_composer as composer_module
from addons.advanced_output.studio import FigureExportWindow
from rfmapping_viewer.figure_output import FigureOutputSession
from rfmapping_viewer.constants import RF_DIFFERENCE_PALETTE, VALUE_MODE_RATE
from rfmapping_viewer.figure_composer import GUIFigureDataProvider
from rfmapping_viewer.figure_export import (
    ExportPage, FigureFormat, PillowFigureRenderer, PlotKind, PlotSpec,
)
from rfmapping_viewer.rf_model import RFMappingData
from test_gui_figure_export import _snapshot, _write_fixture, _write_waveform_fixture
from test_rf_dataset import _write_dataset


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
    output = FigureOutputSession(RFMappingData(_write_fixture(tmp_path)), _snapshot())
    normalized = (ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN, options={"normalize_per_unit": True}),)),)
    shared = (ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN, options={"normalize_per_unit": False}),)),)

    batch = output.prepare_export((17, 42), normalized, normalize_per_unit=True)
    pages, metadata, provider = batch.pages, batch.metadata, batch.provider
    assert metadata["normalization"]["perUnit"] is True
    assert [scale["rf"]["vmax"] for scale in metadata["perUnitScales"]] == [5.0, 7.0]
    assert "sharedRFScale" not in metadata
    assert provider(17, pages[0].plots[0]).options["vmax"] == 5.0
    batch = output.prepare_export((17, 42), shared)
    shared_pages, shared_metadata, shared_provider = batch.pages, batch.metadata, batch.provider
    assert shared_metadata["normalization"]["perUnit"] is False
    assert shared_metadata["sharedRFScale"]["vmax"] == 7.0
    assert shared_provider(17, shared_pages[0].plots[0]).options["vmax"] == 7.0

    output.data.path.write_text(output.data.path.read_text() + " ")
    with pytest.raises(RuntimeError, match="changed after it was loaded"):
        output.prepare_export((17, 42), normalized, normalize_per_unit=True)


def test_prepared_export_verifies_captured_source_before_publish(tmp_path: Path, monkeypatch) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    output = FigureOutputSession(data, _snapshot())
    page = ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN),))
    batch = output.prepare_export((17,), (page,))
    renderer = PillowFigureRenderer((640, 480))
    render_page = renderer.render_page

    def replace_source(*args, **kwargs):
        image = render_page(*args, **kwargs)
        data.path.write_text(data.path.read_text() + " ")
        return image

    monkeypatch.setattr(renderer, "render_page", replace_source)
    destination = tmp_path / "batch"
    with pytest.raises(RuntimeError, match="changed after it was loaded"):
        batch.write(FigureFormat.PNG, destination, renderer=renderer)
    assert not destination.exists()


@pytest.mark.parametrize("per_unit", [False, True])
def test_signed_rf_export_limits_colors_and_provenance(tmp_path: Path, per_unit: bool) -> None:
    data = RFMappingData(_write_dataset(
        tmp_path, unitsSpikeCounts=[[[[4, 1], [2, 2], [2, 1], [0, 0]]],
                                    [[[0, 3], [0, 0], [0, 0], [0, 0]]]],
        unitsSpikeCountsSize=[2, 1, 4, 2], xPositions=[-135, -45, 45, 135], xUnits="deg",
        occupancyTimeSec=[[0.4, 0.4, 0.4, 0]], stimulusPresentationCounts=[[5, 5, 5, 0]],
        timeBinEdges=[-0.2, 0, 0.1],
    ))
    snapshot = replace(
        _snapshot(), value_mode=VALUE_MODE_RATE, rf_source_start=0, rf_source_end=0,
        rf_subtract_source_range=(1, 1), palette="Gray", time_groups=((0, 0), (1, 1)),
        x_groups=tuple((i, i) for i in range(4)), y_groups=((0, 0),), total_degrees=360.0,
    )
    pages = tuple(
        ExportPage(f"{kind.value} {style}", (PlotSpec(kind, options={"normalize_per_unit": per_unit}),),
                   include_details=details)
        for kind in (PlotKind.RF_CARTESIAN, PlotKind.RF_POLAR)
        for style, details in (("Detailed", True), ("Slides", False))
    )
    batch = FigureOutputSession(data, snapshot).prepare_export((41, 7), pages, normalize_per_unit=per_unit)
    frozen, metadata, provider = batch.pages, batch.metadata, batch.provider
    if per_unit:
        assert [row["rf"] for row in metadata["perUnitScales"]] == [
            {"vmin": -2, "vmax": 2, "unit": "Hz"}, {"vmin": -6, "vmax": 6, "unit": "Hz"},
        ]
    else:
        assert metadata["sharedRFScale"] == {"vmin": -6, "vmax": 6, "unit": "Hz", "unitIds": [41, 7]}
    destination = tmp_path / "figures"
    exported = batch.write(FigureFormat.PNG, destination, renderer=PillowFigureRenderer((640, 480)))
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
    )
    unit_id, requested_page, index = FigureExportWindow._preview_request(composer)
    assert unit_id == 42
    assert requested_page is pages[0]
    assert index == 2
    assert requests == [2]


def test_preview_does_not_hash_or_prepare_other_units(tmp_path: Path, monkeypatch) -> None:
    data = RFMappingData(_write_fixture(tmp_path))
    output = FigureOutputSession(data, _snapshot())
    raw = (ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN, options={"normalize_per_unit": False}),)),)
    prepared_units = []
    original = output.data.spatial_group_response_frames

    def prepare(unit_index, *args, **kwargs):
        prepared_units.append(data.unit_pool[unit_index])
        return original(unit_index, *args, **kwargs)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Preview must not freeze exports, hash sources, or scan selected units")

    monkeypatch.setattr(output.data, "spatial_group_response_frames", prepare)
    monkeypatch.setattr(output.data, "capture_waveform_inputs", forbidden)
    monkeypatch.setattr(composer_module, "_hash_frozen_file", forbidden)
    monkeypatch.setattr(GUIFigureDataProvider, "shared_rf_bounds", forbidden)
    # Preview must finish independently while final export preparation holds its lock.
    with output._export_lock:
        preview = output.prepare_preview(42, raw[0])
    preview.render().close()
    assert prepared_units == [42]
    assert preview.plan.pages[0].plots[0].options["normalize_per_unit"] is True
    assert preview.plan.metadata["preview"]["unitId"] == 42


def test_recipe_edits_reuse_scales_without_reusing_old_page_options(tmp_path: Path) -> None:
    output = FigureOutputSession(RFMappingData(_write_fixture(tmp_path)), _snapshot())
    first = PlotSpec(PlotKind.RF_CARTESIAN, options={"frame": (0, 0, 2, 2), "normalize_per_unit": True})
    variants = (
        replace(first, title="New title"),
        replace(first, options={**first.options, "normalize_per_unit": False}),
        replace(first, options={**first.options, "frame": (0, 1, 2, 2)}),
    )
    for template in (first, *variants):
        per_unit = template.options["normalize_per_unit"]
        page = ExportPage("RF", (template,))
        batch = output.prepare_export((17,), (page,), normalize_per_unit=per_unit)
        actual, = batch.pages[0].plots
        assert actual.title == (template.title or "RF map")
        assert actual.options["frame"] == template.options["frame"]
        assert actual.options["normalize_per_unit"] is per_unit
