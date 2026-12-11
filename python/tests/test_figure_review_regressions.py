"""Figure Studio regressions involving two source versions, sparse HD, and legacy RF."""
import gzip
import hashlib
import json
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image, ImageDraw

from addons.advanced_output import studio as composer_module
from rfmapping_viewer.figure_rendering import drawing, traces
from rfmapping_viewer.constants import VALUE_MODE_RATE
from rfmapping_viewer.figure_composer import GUIFigureDataProvider
from rfmapping_viewer.figure_export import (
    ExportPage, ExportPlan, FigureFormat, PlotKind, PlotSpec, export_figures,
)
from rfmapping_viewer.figure_recipe import make_figure_layout
from rfmapping_viewer.rf_model import RFMappingData
from test_figure_recipe_gui import viewer
from test_gui_figure_export import _snapshot, _write_fixture, _write_waveform_fixture
from test_hd_tuning import _payload as hd_payload


def test_composer_keeps_previewed_hd_input_and_hash_after_viewer_switch(viewer, tmp_path):
    curves = [tmp_path / name for name in ("first.tc", "second.tc")]
    for value, path in enumerate(curves, start=1):
        path.write_text(json.dumps({"17": [value] * 180}))
    viewer.data.attach_hd_tuning(curves[0])
    viewer._open_figure_exporter()
    window = viewer._figure_export_window
    raw = (ExportPage("HD", (PlotSpec(PlotKind.HD_LINE),)),)
    preview = window.output.prepare_preview(17, raw[0]).provider
    expected = preview(17, raw[0].plots[0]).data["rates"]
    assert expected and expected == pytest.approx([1] * len(expected))
    viewer.data.attach_hd_tuning(curves[1])

    batch = window.output.prepare_export((17,), raw)
    pages, manifest, export = batch.pages, batch.metadata, batch.provider
    assert export(17, pages[0].plots[0]).data["rates"] == pytest.approx(expected)
    identity, = [item for item in manifest["companions"] if item["kind"] == "headDirection"]
    assert identity["path"] == str(curves[0])
    assert identity["sha256"] == hashlib.sha256(curves[0].read_bytes()).hexdigest()
    live = GUIFigureDataProvider(viewer.data, window.snapshot)(17, raw[0].plots[0])
    assert live.data["rates"] == pytest.approx([2] * len(expected))


@pytest.mark.parametrize("evict", [False, True])
def test_cached_waveform_cannot_be_attributed_to_replaced_template(tmp_path, evict):
    rf, artifact = _write_waveform_fixture(tmp_path)
    data = RFMappingData(rf)
    frozen = data.figure_data_snapshot()
    store = frozen.waveform_store()
    store._template_cache_size = 1
    provider = GUIFigureDataProvider(frozen, _snapshot())
    plot = PlotSpec(PlotKind.WAVEFORM_LOCAL_AVERAGE)
    expected_uv = provider(17, plot).data["matrix"]
    assert np.max(np.abs(expected_uv)) > 0
    if evict:
        store.load_unit_template(42)
        assert 17 not in store.cached_unit_ids
    template = artifact / "Unit17" / "template_uv.csv.gz"
    with gzip.open(template, "rt") as source:
        header, *samples = source.read().splitlines()
    replacement = template.with_suffix(".tmp")
    with gzip.open(replacement, "wt") as target:
        target.write(header + "\n")
        for line in samples:
            index, *channels = line.split(",")
            target.write(",".join([index, *(str(float(value) * 10) for value in channels)]) + "\n")
    replacement.replace(template)

    with pytest.raises(RuntimeError, match="changed after it was loaded"):
        frozen.capture_waveform_inputs((17,))
    if evict:
        with pytest.raises(RuntimeError, match="changed after it was loaded"):
            store.load_unit_template(17)
    reopened = GUIFigureDataProvider(RFMappingData(rf), _snapshot())
    np.testing.assert_allclose(reopened(17, plot).data["matrix"], np.asarray(expected_uv) * 10)


def test_legacy_document_rejects_hz_layout_before_install(viewer, tmp_path, monkeypatch):
    source = viewer.data.path
    payload = json.loads(source.read_text())
    payload.pop("stimulusPresentationCounts")
    source.write_text(json.dumps(payload))
    viewer._install_reloaded_document(RFMappingData(source))
    viewer._open_figure_exporter()
    window = viewer._figure_export_window
    previous, pages = window.snapshot, window.pages
    layout = make_figure_layout(window.data, replace(previous, value_mode=VALUE_MODE_RATE), pages, False, "PNG")
    saved = tmp_path / "rate.rfmlayout"
    saved.write_text(json.dumps(layout))
    errors = []
    monkeypatch.setattr(composer_module.filedialog, "askopenfilename", lambda **kwargs: str(saved))
    monkeypatch.setattr(composer_module.messagebox, "showerror", lambda title, message, **kwargs: errors.append(message))
    window._load_layout()
    assert len(errors) == 1 and "presentation counts" in errors[0]
    assert window.snapshot is previous and window.pages is pages


def test_sparse_hd_curve_exports_multiple_units(tmp_path):
    data = RFMappingData(_write_fixture(tmp_path))
    hd = hd_payload()
    hd["unit_id"] = [17, 42]
    for index in range(40, 130):
        hd["occupancy_samples"][index] = 0
        hd["occupancy_time_s"][index] = 0
        for counts, rates in zip(hd["spike_counts"], hd["firing_rate_hz"]):
            counts[index] = 0
            rates[index] = None
    tc = tmp_path / "sparse.tc"
    tc.write_text(json.dumps(hd))
    data.attach_hd_tuning(tc)
    provider = GUIFigureDataProvider(data, replace(_snapshot(), hd_display_bins=180, hd_smoothing=False))
    plots = tuple(PlotSpec(kind) for kind in (PlotKind.HD_LINE, PlotKind.HD_POLAR))
    rates = provider(42, plots[0]).data["rates"]
    assert np.isnan(rates[45]) and np.isfinite(rates[135])
    pages = (ExportPage("HD", plots),)
    result = export_figures(ExportPlan(FigureFormat.PNG, (17, 42), pages, tmp_path / "batch"), data_provider=provider)
    assert result.page_count == 2
    for path in result.files:
        with Image.open(path) as image:
            assert image.getpixel((0, 0)) == (255, 255, 255)
            assert np.any(np.all(np.asarray(image) == [37, 99, 235], axis=2))


@pytest.mark.parametrize("kind,draw_plot", [
    (PlotKind.HD_LINE, traces.draw_line),
    (PlotKind.HD_POLAR, traces.draw_polar_line),
])
def test_hd_gaps_have_no_interpolated_line_and_empty_curve_is_labeled(kind, draw_plot, monkeypatch):
    options = {"show_axes": False, "color": "#ff0044"}
    plot = PlotSpec(kind, data={"angles_deg": [0, 90, 180, 270], "rates": [None, 1, 1, 1]}, options=options)
    with Image.new("RGB", (200, 200), "white") as image:
        draw = ImageDraw.Draw(image)
        draw_plot(draw, (0, 0, 200, 200), plot)
        ink = np.all(np.asarray(image) == [255, 0, 68], axis=2)
        assert ink.any()
        # A bridge across the missing 0° sample would cross the middle.
        assert not ink[85:115, 85:115].any()

        labels = []
        monkeypatch.setattr(drawing, "draw_unavailable", lambda _draw, _box, message: labels.append(message))
        empty = replace(plot, data={"angles_deg": [0, 90], "rates": [None, float("nan")]})
        draw_plot(draw, (0, 0, 200, 200), empty)
        assert labels == ["No sampled HD directions"]
