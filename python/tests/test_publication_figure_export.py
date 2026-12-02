from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from xml.etree import ElementTree

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader

from rfmapping_viewer.figure_export import (
    ExportPage,
    ExportPlan,
    FigureExportValidationError,
    PillowFigureRenderer,
    PlotKind,
    PlotSpec,
    export_figures,
)


def test_slide_panel_uses_physical_ticks_without_the_report_heading(monkeypatch):
    drawn = []
    original = ImageDraw.ImageDraw.text

    def recording_text(draw, pos, text, *args, **kwargs):
        drawn.append(str(text))
        return original(draw, pos, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", recording_text)
    plot = PlotSpec(
        PlotKind.RF_CARTESIAN,
        [[3.0] * 30 for _ in range(7)],
        title="RF analysis",
        options={
            "subtitle": "Mean aggregation",
            "x_values": list(range(-174, 175, 12)),
            "y_values": list(range(36, -37, -12)),
            "x_unit": "°", "y_unit": "°", "value_unit": "Hz", "vmin": 0,
        },
    )
    renderer = PillowFigureRenderer((1000, 650))
    with renderer.render_preview(7, ExportPage("Page 1", [plot], include_details=False)) as image:
        assert image.mode == "RGB"
        assert image.getpixel((0, 0)) == (255, 255, 255)
    assert {"Stimulus X (°)", "Stimulus Y (°)", "3 Hz", "0 Hz"} <= set(drawn)
    assert {"-180", "-120", "-60", "0", "60", "120", "180", "-36", "36"} <= set(drawn)
    assert not {"Unit 7 - Page 1", "RF analysis", "Mean aggregation"} & set(drawn)
    drawn.clear()
    renderer.render_preview(7, ExportPage("Page 1", [plot])).close()
    assert {"Unit 7 - Page 1", "RF analysis", "Mean aggregation"} <= set(drawn)


def test_slide_ticks_stay_on_samples_for_an_irregular_spatial_axis(monkeypatch):
    drawn = []
    original = ImageDraw.ImageDraw.text

    def recording_text(draw, pos, text, *args, **kwargs):
        drawn.append(str(text))
        return original(draw, pos, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", recording_text)
    matrix = [[1, 2, 3, 4, 5]]
    plot = PlotSpec("rf.cartesian", matrix, options={
        "x_values": [12, 19, 158, 203, 520], "x_unit": "px",
        "y_values": [3], "y_unit": "°", "show_colorbar": False,
    })
    PillowFigureRenderer((600, 400)).render_page(
        4, ExportPage("Mixed units", [plot], include_details=False)
    ).close()
    assert {"12", "19", "158", "203", "520", "Stimulus X (px)", "Stimulus Y (°)"} <= set(drawn)
    assert "0" not in drawn


def test_slide_panels_keep_curve_keys_and_remove_selection_diagnostics(monkeypatch):
    drawn = []
    original = ImageDraw.ImageDraw.text

    def recording_text(draw, pos, text, *args, **kwargs):
        drawn.append(str(text))
        return original(draw, pos, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", recording_text)
    timeline = PlotSpec("timeline.current", {
        "times": [-5, 5], "time_edges": [-10, 0, 10],
        "totals": [2, 8], "selected": [1, 2], "frames": [[[0, 1]], [[1, 2]]],
        "value_unit": "Hz", "selection_start_index": 1, "active_index": 1,
    }, options={"value_unit": "Hz"})
    plots = [
        timeline,
        PlotSpec("hd.line", {"angles_deg": [0, 180], "rates": [2, 5]}),
        PlotSpec("hd.polar", {"angles_deg": [0, 180], "rates": [2, 5]}),
        PlotSpec("probe", {"points": [{"x": 0, "y": 0, "label": "Unit 813"}]}),
        PlotSpec("waveform.local_average", {
            "matrix": [[-2, 5]], "times_ms": [0, 1],
            "channel_labels": ["ch 54 · x 32 y 140 · s1"], "best_channel_row": 0,
        }),
        PlotSpec("rf.polar", {"unavailable": "Recording missing: technical diagnostic"}),
    ]
    renderer = PillowFigureRenderer()
    with renderer.render_page(813, ExportPage("Poster", plots, include_details=False)) as image:
        assert (124, 58, 237) not in {color for _, color in image.getcolors(image.width * image.height)}
    assert {
        "Time (ms)", "all positions", "selected cell", "8 Hz", "-5 ms", "5 ms",
        "Head direction (deg)", "Firing rate (Hz)", "Radius 0–5 Hz", "90°",
        "ch 54", "Time from spike alignment (ms)", "No data",
    } <= set(drawn)
    assert not any("813" in item or "technical" in item or " · " in item or "[" in item for item in drawn)


@pytest.mark.parametrize("ext", ["png", "svg", "pdf"])
def test_mixed_page_styles_match_exported_pixels_and_manifest(ext, tmp_path: Path):
    path = tmp_path / ("report.pdf" if ext == "pdf" else "figures")
    plot = PlotSpec("rf.cartesian", [[1, 2, 3]])
    pages = [ExportPage("Poster", [plot], False), ExportPage("Analysis", [plot])]
    plan = ExportPlan(ext, [17], pages, path)
    renderer = PillowFigureRenderer((650, 400))
    result = export_figures(plan, renderer=renderer)
    assert result.page_count == 2
    with renderer.render_preview(17, pages[0]) as preview:
        if ext == "pdf":
            reader = PdfReader(path)
            manifest = json.loads(reader.metadata["/RFMExportManifest"])
            embedded = reader.pages[0]["/Resources"]["/XObject"]["/image"].get_object()
            assert embedded.get_data() == preview.tobytes()
        else:
            manifest = json.loads((path / "manifest.json").read_text())
            if ext == "png":
                file = result.files[0]
            else:
                node = ElementTree.parse(result.files[0]).getroot()[0]
                file = io.BytesIO(base64.b64decode(node.attrib["href"].split(",", 1)[1]))
            with Image.open(file) as image:
                assert image.mode == "RGB"
                assert preview.size == image.size
                assert preview.tobytes() == image.tobytes()
    assert manifest["spec"]["pages"][0]["includeDetails"] is False
    assert manifest["spec"]["pages"][1].get("includeDetails", True) is True


def test_invalid_page_style_is_rejected():
    with pytest.raises(FigureExportValidationError, match="include_details"):
        ExportPage("Poster", [PlotSpec("rf.cartesian", [[1]])], "false")
