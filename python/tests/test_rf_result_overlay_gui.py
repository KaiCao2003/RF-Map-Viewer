from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

import rfmapping_gui as gui
import rfmapping_viewer.inspector as inspector_module
from addon_test_support import select_sync_partners
from gui_test_support import current_rf_payload, tk_test_root
from rfmapping_viewer.rf_model import RFMappingData
from rfmapping_viewer.rf_results import RFResultSource
from rfmapping_viewer.settings import ViewerSettings, load_viewer_settings, save_viewer_settings
from rfmapping_viewer.tk_support import TK_AVAILABLE, tk, ttk
from test_document_reload_tk import wait_for
from test_rf_results import write_result


@pytest.fixture
def app(tmp_path):
    tk_test_root()
    payload = current_rf_payload({
        "unitsSpikeCounts": np.full((2, 2, 3, 3), 10, dtype=int).tolist(),
        "unitsSpikeCountsSize": [2, 2, 3, 3], "unitPool": [7, 8],
        "xPositions": [-90, 0, 90], "yPositions": [-15, 15],
        "timeBinEdges": [-.1, 0, .1, .2],
    })
    path = tmp_path / "mapping.json"
    path.write_text(json.dumps(payload))
    settings = replace(
        ViewerSettings(), rf_filter_units_with_zero_bins=False,
        show_tuning_curve=False, auto_load_tuning_curve=False,
        show_probe_layout=False, auto_load_probe_layout=False, show_waveform=False,
        rf_result_overlay_layers=("excitatory_2d", "excitatory_1d"), rf_result_overlay_width=3.5,
        rf_result_overlay_2d_color="#125e20", rf_result_overlay_1d_color="#ab8200",
        rf_result_overlay_overlap_color="#cf6c15",
    )
    preferences = tmp_path / "settings.json"
    save_viewer_settings(settings, preferences)
    data = RFMappingData(path)
    source = RFResultSource.from_document(data)
    mask = np.array([[[1, 0, 0], [0, 0, 1]], [[0, 0, 0], [0, 0, 0]]], dtype=np.uint8)
    center = np.zeros_like(mask)
    center[0, 1, 2] = 1
    write_result(source, ids=(7, 8), mask=mask, center=center)
    write_result(source, "1d", ids=(7, 8), mask=np.array([[[1, 0, 0]], [[0, 0, 0]]], dtype=np.uint8))
    with (
        mock.patch.object(gui, "viewer_settings_path", return_value=preferences),
        mock.patch.object(gui, "list_recent_documents", return_value=[]),
        mock.patch.object(gui, "record_recent_document"),
    ):
        viewer = gui.RFMViewer(data)
    viewer.geometry("1320x840")
    viewer.results_pane.dimension.set("Both")
    if viewer._optional_autoload_after is not None:
        viewer.after_cancel(viewer._optional_autoload_after)
        viewer._optional_autoload_after = None
    viewer.update()
    try:
        yield viewer
    finally:
        try:
            if viewer.winfo_exists():
                viewer.destroy()
            if viewer._app_root.winfo_exists():
                viewer._app_root.destroy()
        except tk.TclError:
            pass


def draw(app, tab):
    app._select_tab_key(tab)
    app._sync_context_controls()
    app.update_idletasks()
    app._draw_active_tab(update_optional_views=False)
    app.update_idletasks()


def canvas_bounds(canvas):
    return (canvas.winfo_rootx(), canvas.winfo_rooty(), canvas.winfo_width(), canvas.winfo_height())


def native_overlay(app):
    canvas = app.canvases["rf"]
    return {
        next(tag for tag in canvas.gettags(item) if tag.startswith("rf-source-")): (
            canvas.type(item), canvas.coords(item), canvas.itemcget(item, "outline"),
            canvas.itemcget(item, "fill"), float(canvas.itemcget(item, "width")),
        )
        for item in canvas.find_withtag("rf-result-overlay")
    }


def legend_labels(canvas):
    return [canvas.itemcget(item, "text") for item in canvas.find_withtag("rf-result-legend")
            if canvas.type(item) == "text"]


pytestmark = pytest.mark.skipif(not TK_AVAILABLE, reason="Tk is unavailable")


def test_selected_rf_results_and_delay_canvases_are_visible_hit_targets(app):
    for tab in ("rf", "results", "delay", "results", "rf"):
        draw(app, tab)
        app.lift()
        app.update()
        canvas = app.canvases["rf" if tab in {"rf", "results"} else "delay"]
        assert canvas.winfo_ismapped()
        x = canvas.winfo_rootx() + canvas.winfo_width() // 2
        y = canvas.winfo_rooty() + canvas.winfo_height() // 2
        assert app.winfo_containing(x, y) is canvas, f"{tab} canvas is covered by another notebook page"
        if tab == "delay":
            assert not app.rf_split_container.winfo_ismapped()


def test_new_settings_window_takes_focus_and_supports_keyboard_traversal(app):
    app.focus_force()
    app.update()
    app._show_settings()
    app.update()
    settings = app._app_root._rfm_settings_window
    assert app.focus_get().winfo_toplevel() is settings
    focused = settings.focus_get()
    focused.event_generate("<Tab>")
    settings.update()
    focused = settings.focus_get()
    assert focused is not settings
    assert focused.winfo_toplevel() is settings
    initial = settings.notebook.index("current")
    focused.event_generate("<Control-Tab>")
    settings.update()
    assert settings.notebook.index("current") == (initial + 1) % len(settings.notebook.tabs())


def test_settings_wheel_scrolls_over_form_controls_before_their_classes_and_cleans_up(app):
    combo_binding = app.tk.call("bind", "TCombobox", "<MouseWheel>")
    app._show_settings()
    settings = app._app_root._rfm_settings_window
    settings.geometry("720x640")
    settings.notebook.select(settings._tab_widget_by_name["RF Map"])
    settings.update()
    canvas = settings._tab_canvases[str(settings.notebook.select())]
    form = settings.rf_zero_bin_threshold_entry.master
    widgets = [canvas, form]
    for kind in (ttk.Label, ttk.Entry, ttk.Combobox, ttk.Spinbox):
        widgets.append(next(widget for widget in form.winfo_children() if isinstance(widget, kind)))
    values = (settings.rf_palette_var.get(), settings.rf_smooth_radius_var.get())
    for widget in widgets:
        canvas.yview_moveto(0)
        assert widget.bindtags()[0] == settings._form_scroll_tag
        widget.event_generate("<MouseWheel>", delta=-120)
        settings.update_idletasks()
        assert canvas.yview()[0] > 0, f"Wheel over {widget.winfo_class()} did not scroll the form"
        assert (settings.rf_palette_var.get(), settings.rf_smooth_radius_var.get()) == values
    tag = settings._form_scroll_tag
    sequences = settings._form_scroll_sequences.copy()
    commands = settings._form_scroll_commands.copy()
    assert tag not in app.value_mode_combo.bindtags()
    assert app.tk.call("bind", "TCombobox", "<MouseWheel>") == combo_binding
    settings.destroy()
    assert all(not app.tk.call("bind", tag, sequence) for sequence in sequences)
    assert all(not app.tk.call("info", "commands", command) for command in commands)
    assert app.tk.call("bind", "TCombobox", "<MouseWheel>") == combo_binding


def test_settings_precise_touchpad_scroll_uses_only_vertical_pixel_delta(app):
    if not app.tk.call("info", "commands", "tk::PreciseScrollDeltas"):
        pytest.skip("requires Tk 9 precise trackpad events")
    app._show_settings()
    settings = app._app_root._rfm_settings_window
    settings.geometry("720x640")
    settings.notebook.select(settings._tab_widget_by_name["RF Map"])
    settings.update()
    canvas = settings._tab_canvases[str(settings.notebook.select())]
    form = settings.rf_zero_bin_threshold_entry.master
    combo = next(widget for widget in form.winfo_children() if isinstance(widget, ttk.Combobox))
    value = combo.get()
    canvas.yview_moveto(0)
    # Tk packs signed x/y deltas into the high/low 16 bits respectively.
    combo.event_generate("<TouchpadScroll>", delta=(-20 & 0xffff))
    settings.update_idletasks()
    assert canvas.yview()[0] > 0
    assert combo.get() == value
    position = canvas.yview()
    combo.event_generate("<TouchpadScroll>", delta=(20 << 16))
    settings.update_idletasks()
    assert canvas.yview() == position
    canvas.event_generate("<TouchpadScroll>", delta=20)
    settings.update_idletasks()
    assert canvas.yview()[0] < position[0]


def test_settings_precise_scroll_moves_actual_canvas_by_scaled_pixels(app):
    app._show_settings()
    settings = app._app_root._rfm_settings_window
    settings.geometry("720x640")
    settings.notebook.select(settings._tab_widget_by_name["RF Map"])
    settings.update()
    canvas = settings._tab_canvases[str(settings.notebook.select())]
    form = settings.rf_zero_bin_threshold_entry.master
    combo = next(widget for widget in form.winfo_children() if isinstance(widget, ttk.Combobox))
    created = []
    # Exercise the real Canvas even on Tk 8.6, which has no native precise
    # event/parser. Canvas accepts moveto fractions, not scroll "pixels".
    for name, function in (
        ("tk::PreciseScrollDeltas", lambda _packed: (0, -20)),
        ("tk::ScaleNum", lambda value: float(value) * 2),
    ):
        if not app.tk.call("info", "commands", name):
            app.tk.createcommand(name, function)
            created.append(name)
    try:
        canvas.yview_moveto(0)
        before = canvas.canvasy(0)
        value = combo.get()
        expected = app.tk.getdouble(app.tk.call("tk::ScaleNum", 20))
        event = SimpleNamespace(widget=combo, delta=(-20 & 0xffff))
        assert settings._scroll_form(event, precise=True) == "break"
        settings.update_idletasks()
        assert canvas.canvasy(0) - before == pytest.approx(expected, abs=1)
        assert combo.get() == value
    finally:
        for name in created:
            app.tk.deletecommand(name)


def test_timeline_precise_scroll_moves_canvas_and_preserves_viewport_state(app):
    draw(app, "timeline")
    canvas = app.canvases["timeline"]
    canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), canvas.winfo_height() * 3))
    created = []
    for name, function in (
        ("tk::PreciseScrollDeltas", lambda _packed: (0, -20)),
        ("tk::ScaleNum", lambda value: float(value) * 2),
    ):
        if not app.tk.call("info", "commands", name):
            app.tk.createcommand(name, function)
            created.append(name)
    try:
        canvas.yview_moveto(0)
        before = canvas.canvasy(0)
        expected = app.tk.getdouble(app.tk.call("tk::ScaleNum", 20))
        with mock.patch.object(app, "_publish_pairing_state_if_changed") as publish:
            event = SimpleNamespace(widget=canvas, delta=(-20 & 0xffff))
            assert app._on_timeline_mousewheel(event, precise=True) == "break"
            assert canvas.canvasy(0) - before == pytest.approx(expected, abs=1)
            first, last = canvas.yview()
            assert app._timeline_scroll_fraction == pytest.approx(gui.timeline_scroll_progress(first, last))
            publish.assert_called_once_with()
        canvas.event_generate("<MouseWheel>", delta=-120)
        assert canvas.canvasy(0) > before + expected
    finally:
        for name in created:
            app.tk.deletecommand(name)


def test_timeline_native_touchpad_binding_scrolls_only_vertical_delta(app):
    if not app.tk.call("info", "commands", "tk::PreciseScrollDeltas"):
        pytest.skip("requires Tk 9 precise trackpad events")
    draw(app, "timeline")
    canvas = app.canvases["timeline"]
    canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), canvas.winfo_height() * 3))
    canvas.yview_moveto(0)
    canvas.event_generate("<TouchpadScroll>", delta=(-20 & 0xffff))
    app.update_idletasks()
    assert canvas.yview()[0] > 0
    position = canvas.yview()
    canvas.event_generate("<TouchpadScroll>", delta=(20 << 16))
    app.update_idletasks()
    assert canvas.yview() == position
    canvas.event_generate("<TouchpadScroll>", delta=20)
    app.update_idletasks()
    assert canvas.yview()[0] < position[0]


@pytest.mark.parametrize("polar,flip,grouped,expanded", [
    (False, False, False, False), (False, True, True, True),
    (True, False, False, True), (True, True, True, False),
])
def test_rf_and_results_keep_identical_canvas_and_grid_through_switches_and_resize(app, polar, flip, grouped, expanded):
    app.polar_layout_var.set(polar)
    app.flip_y_var.set(flip)
    app.x_bins_var.set(1 if grouped else 3)
    app.y_bins_var.set(1 if grouped else 2)
    app.display_expanded_var.set(expanded)
    canvas = app.canvases["rf"]
    for size in ("1120x720", "1540x940"):
        app.geometry(size)
        draw(app, "rf")
        bounds = canvas_bounds(canvas)
        layout = app._canvas_layouts["rf"].copy()
        outlines = native_overlay(app)
        draw(app, "results")
        assert app.canvases["rf"] is canvas
        assert canvas_bounds(canvas) == bounds
        assert app._canvas_layouts["rf"] == layout
        result_shapes = native_overlay(app)
        assert result_shapes.keys() == outlines.keys()
        for source, expected in outlines.items():
            actual = result_shapes[source]
            assert actual[:3] == expected[:3]
            assert expected[3] == ""
            assert actual[3] == actual[2]
            assert actual[4] == expected[4]
        draw(app, "rf")
        assert canvas_bounds(canvas) == bounds
        assert app._canvas_layouts["rf"] == layout


@pytest.mark.parametrize("mode,expected", [
    ("None", {}),
    ("2D", {"rf-source-0-0": "#125e20", "rf-source-1-2": "#125e20"}),
    ("1D", {"rf-source-0-0": "#ab8200", "rf-source-1-0": "#ab8200"}),
    ("Both", {"rf-source-0-0": "#cf6c15", "rf-source-1-0": "#ab8200", "rf-source-1-2": "#125e20"}),
])
def test_rf_overlay_modes_color_native_bins_and_preserve_saved_files(app, mode, expected):
    source_files = [app.data.path, app.data.path.with_suffix(".npz"), app.data.path.with_name("mapping_1d.npz")]
    original = {path: path.read_bytes() for path in source_files}
    layers = {"None": (), "2D": ("excitatory_2d",), "1D": ("excitatory_1d",),
              "Both": ("excitatory_2d", "excitatory_1d")}[mode]
    app.settings = replace(app.settings, rf_result_overlay_layers=layers)
    draw(app, "rf")
    items = native_overlay(app)
    assert items.keys() == expected.keys()
    for source, color in expected.items():
        kind, _coords, outline, fill, width = items[source]
        assert kind == "rectangle"
        assert outline == color
        assert fill == ""
        assert width == 3.5
    assert {path: path.read_bytes() for path in source_files} == original


@pytest.mark.parametrize("polar", [False, True])
def test_all_four_checkboxes_preserve_each_polarity_and_native_bins(app, polar):
    source = app.results_pane.source
    mask = np.array([[[1, 0, 0], [0, 1, 0]], [[0, 0, 0], [0, 0, 0]]], dtype=np.uint8)
    write_result(source, rf_type="inhibitory", ids=(7, 8), mask=mask)
    write_result(source, "1d", "inhibitory", ids=(7, 8),
                 mask=np.array([[[0, 1, 0]], [[0, 0, 0]]], dtype=np.uint8))
    originals = {path: path.read_bytes() for path in source.path.parent.glob("*.npz")}
    app.polar_layout_var.set(polar)
    for layer in ("inhibitory_2d", "inhibitory_1d"):
        app.rf_result_overlay_checks[layer].invoke()
    draw(app, "rf")
    assert app.settings.rf_result_overlay_layers == (
        "excitatory_2d", "excitatory_1d", "inhibitory_2d", "inhibitory_1d",
    )
    canvas = app.canvases["rf"]
    excitatory = canvas.find_withtag("rf-polarity-excitatory")
    inhibitory = canvas.find_withtag("rf-polarity-inhibitory")
    assert len(excitatory) == len(inhibitory) == 3
    assert {canvas.itemcget(item, "dash") for item in excitatory} == {""}
    assert {canvas.itemcget(item, "dash") for item in inhibitory} == {"5 3"}
    assert {canvas.itemcget(item, "outline") for item in inhibitory} == {"#af52de", "#00a1b5", "#5856d6"}
    assert legend_labels(canvas) == [
        "Excitatory 2D", "Excitatory 1D", "Excitatory Overlap",
        "Inhibitory 2D", "Inhibitory 1D", "Inhibitory Overlap",
    ]
    for polarity in ("excitatory", "inhibitory"):
        for dimension in ("2D", "1D"):
            assert f"{dimension} {polarity}" in app.results_pane.details.get()
    # Turning off one checkbox leaves the other three layers selected.
    app.rf_result_overlay_checks["excitatory_2d"].invoke()
    draw(app, "rf")
    assert app.settings.rf_result_overlay_layers == ("excitatory_1d", "inhibitory_2d", "inhibitory_1d")
    assert len(canvas.find_withtag("rf-polarity-inhibitory")) == 3
    assert {path: path.read_bytes() for path in originals} == originals


def test_overlay_shortcuts_toggle_one_layer_and_preserve_choices_when_hidden(app):
    app.rf_result_overlay_checks["inhibitory_1d"].invoke()
    app._toggle_rf_result_overlay("excitatory_1d")
    assert app.settings.rf_result_overlay_layers == ("excitatory_2d", "inhibitory_1d")
    app._toggle_rf_result_overlay("excitatory_1d")
    assert app.settings.rf_result_overlay_layers == ("excitatory_2d", "excitatory_1d", "inhibitory_1d")
    app._toggle_rf_result_overlay(None)
    selected = ("excitatory_2d", "excitatory_1d", "inhibitory_1d")
    assert app.settings.rf_result_overlay_layers == selected
    assert not app.settings.rf_result_overlay_enabled
    assert tuple(layer for layer, variable in app.rf_result_overlay_vars.items() if variable.get()) == selected
    draw(app, "rf")
    assert not native_overlay(app)
    app._toggle_rf_result_overlay(None)
    draw(app, "rf")
    assert app.settings.rf_result_overlay_enabled
    assert app.settings.rf_result_overlay_layers == selected
    assert native_overlay(app)


def test_document_and_settings_controls_use_their_own_tk_interpreter(app, tmp_path, monkeypatch):
    # An embedded viewer can start while another Tk application owns the default interpreter.
    monkeypatch.setattr(tk, "_default_root", app._app_root)
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: tmp_path / "other-settings.json")
    monkeypatch.setattr(gui, "record_recent_document", lambda path: None)
    monkeypatch.setattr(gui, "list_recent_documents", lambda: [])
    other = gui.RFMViewer(RFMappingData(app.data.path))
    try:
        other._toggle_display_controls()
        other.update()
        other.rf_result_overlay_checks["inhibitory_1d"].invoke()
        assert "inhibitory_1d" in other.settings.rf_result_overlay_layers
        assert "inhibitory_1d" not in app.settings.rf_result_overlay_layers

        other._show_settings()
        dialog = other._app_root._rfm_settings_window
        entry = dialog.rf_result_overlay_width_entry
        entry.delete(0, "end")
        entry.insert(0, "2.5")
        assert dialog.rf_result_overlay_width_var.get() == "2.5"
    finally:
        other._quit_application()


def test_overlay_last_selection_is_saved_without_other_window_settings(app):
    defaults = app._app_root._rfm_settings
    app.settings = replace(app.settings, rf_palette="Viridis")
    app._show_settings()
    settings_window = app._app_root._rfm_settings_window
    settings_window.rf_sum_start_var.set("25")

    app.rf_result_overlay_checks["inhibitory_1d"].invoke()
    app._toggle_rf_result_overlay("excitatory_1d")
    app._toggle_rf_result_overlay(None)
    expected = replace(
        defaults, rf_result_overlay_enabled=False,
        rf_result_overlay_layers=("excitatory_2d", "inhibitory_1d"),
    )
    assert load_viewer_settings(app._app_root._rfm_settings_path) == expected
    assert app._app_root._rfm_settings == expected
    assert app.settings.rf_palette == "Viridis"
    assert not settings_window.rf_result_overlay_enabled_var.get()
    assert tuple(
        layer for layer, variable in settings_window.rf_result_overlay_vars.items()
        if variable.get()
    ) == expected.rf_result_overlay_layers
    assert settings_window.rf_sum_start_var.get() == "25"

    app._toggle_rf_result_overlay(None)
    expected = replace(expected, rf_result_overlay_enabled=True)
    assert load_viewer_settings(app._app_root._rfm_settings_path) == expected
    assert app._app_root._rfm_settings == expected


@pytest.mark.parametrize("grouped", [False, True], ids=["all-windows", "named-group"])
def test_synced_overlays_draw_each_documents_own_mask(app, tmp_path, grouped):
    other_path = tmp_path / "other.json"
    other_path.write_bytes(app.data.path.read_bytes())
    source = replace(RFResultSource.from_document(app.data), path=other_path)
    mask = np.zeros((2, 2, 3), dtype=np.uint8)
    mask[0, 1, 1] = 1
    write_result(source, ids=(7, 8), mask=mask)
    other = app._open_json_window(other_path)
    try:
        other._toggle_rf_result_overlay(None)
        app.rf_result_overlay_checks["excitatory_1d"].invoke()
        if grouped:
            select_sync_partners(app, [other])
        else:
            app._toggle_basic_sync()
        draw(app, "rf")
        draw(other, "rf")
        assert set(native_overlay(app)) == {"rf-source-0-0", "rf-source-1-2"}
        assert set(native_overlay(other)) == {"rf-source-1-1"}
        assert other.rf_result_overlay_enabled_var.get()
        assert not other.rf_result_overlay_vars["excitatory_1d"].get()

        other._toggle_rf_result_overlay(None)
        assert not app.rf_result_overlay_enabled_var.get()
        assert not native_overlay(app)
        other.rf_result_overlay_checks["inhibitory_2d"].invoke()
        assert app.rf_result_overlay_vars["inhibitory_2d"].get()
        app._toggle_rf_result_overlay(None)
        assert set(native_overlay(other)) == {"rf-source-1-1"}
    finally:
        other.destroy()


@pytest.mark.parametrize("grouped", [False, True], ids=["all-windows", "named-group"])
def test_synced_bar_and_square_use_their_own_editable_layers(app, tmp_path, grouped):
    payload = json.loads(app.data.path.read_text())
    stripe = np.zeros((2, 1, 3), dtype=np.uint8)
    stripe[:, 0, 2] = 1

    def mapping(name, geometry):
        path = tmp_path / name
        path.write_text(json.dumps({**payload, "stimulusGeometry": geometry}))
        source = replace(app.results_pane.source, path=path)
        for polarity in ("excitatory", "inhibitory"):
            write_result(source, "2d", polarity, ids=(7, 8))
            write_result(source, "1d", polarity, ids=(7, 8), mask=stripe)
        return path

    def assert_layers(viewer, expected, *, empty=False):
        checked = [layer for layer, var in viewer.rf_result_overlay_vars.items() if var.get()]
        assert checked == expected
        draw(viewer, "rf")
        labels = [f"{polarity.title()} {dim.upper()}" for polarity, dim in (layer.split("_") for layer in expected)]
        assert legend_labels(viewer.canvases["rf"]) == ([] if empty else labels)

    app._load_json_path(mapping("square.json", "square"))
    bar = app._open_json_window(mapping("bar.json", "vertical_bar_full_height"))
    windows = [bar]
    try:
        if grouped:
            select_sync_partners(app, [bar])
        else:
            bar._toggle_basic_sync()
        square_layers = ["excitatory_2d", "inhibitory_2d"]
        bar_layers = ["excitatory_1d", "inhibitory_1d"]
        assert_layers(app, square_layers)
        assert_layers(bar, bar_layers)
        bar._step_unit(1)
        assert app._selected_unit_id_value() == 8
        assert_layers(app, square_layers, empty=True)  # Unit 8 has a 1D result on both maps.
        assert_layers(bar, bar_layers)
        bar._step_unit(-1)

        bar.rf_result_overlay_checks["inhibitory_1d"].invoke()
        late = app._open_json_window(mapping("late-bar.json", "vertical_bar_full_height"))
        windows.append(late)
        if grouped:
            late.workspace.assign(late, app.workspace.membership[app])
        assert_layers(late, ["excitatory_1d"])
        assert_layers(app, square_layers)

        app._app_root._rfm_active_viewer = app
        app._show_settings()
        dialog = app._app_root._rfm_settings_window
        dialog.notebook.select(dialog._tab_widget_by_name["Sync"])
        for layer, var in dialog.sync_overlay_vars["square"].items():
            var.set(layer == "inhibitory_1d")
        dialog.rf_result_overlay_style_var.set("Region outlines")
        dialog._save()
        saved = load_viewer_settings(app._app_root._rfm_settings_path)
        assert saved.rf_result_overlay_style == "Region outlines"
        assert all(viewer.settings.rf_result_overlay_style == "Region outlines" for viewer in (app, bar, late))
        assert saved.sync_overlay_layers.square == ("inhibitory_1d",)
        assert saved.sync_overlay_layers.bar == ("excitatory_1d",)
        assert_layers(app, ["inhibitory_1d"])
        assert_layers(bar, ["excitatory_1d"])
        assert_layers(late, ["excitatory_1d"])

        app._show_settings()
        dialog = app._app_root._rfm_settings_window
        dialog.sync_field_vars["rf_overlay_layers"].set(False)
        dialog._commit(close=False)
        assert_layers(app, ["inhibitory_1d"])
        bar.rf_result_overlay_checks["excitatory_1d"].invoke()
        assert_layers(bar, [])
        assert_layers(late, ["excitatory_1d"])
        dialog.sync_field_vars["rf_overlay_layers"].set(True)
        dialog._save()
        assert_layers(bar, ["excitatory_1d"])
        assert_layers(app, ["inhibitory_1d"])
    finally:
        for window in reversed(windows):
            window.destroy()


@pytest.mark.parametrize("grouped", [False, True], ids=["all-windows", "named-group"])
def test_settings_select_what_to_sync_in_a_live_session(app, tmp_path, grouped):
    other_path = tmp_path / "other.json"
    payload = json.loads(app.data.path.read_text())
    payload["unitPool"] = [8, 9]
    other_path.write_text(json.dumps(payload))
    other = app._open_json_window(other_path)
    try:
        if grouped:
            select_sync_partners(app, [other])
        else:
            app._toggle_basic_sync()
        assert app._unit_navigation_ids() == [7, 8, 9]
        root = app._app_root
        root._rfm_active_viewer = app
        app._show_settings()
        window = root._rfm_settings_window
        window.notebook.select(window._tab_widget_by_name["Sync"])
        for var in window.sync_field_vars.values():
            var.set(False)
        window._commit(close=False)
        assert load_viewer_settings(root._rfm_settings_path).sync_fields == ()
        assert other._unit_navigation_ids() == [8, 9]
        assert other._selected_unit_id_value() == 8
        app._toggle_rf_result_overlay(None)
        app.rf_result_overlay_checks["excitatory_1d"].invoke()
        other._step_unit(1)
        other.palette_var.set("Viridis")
        other._on_control_changed()
        assert app._selected_unit_id_value() == 7
        assert app.palette_var.get() == "Gray"
        assert other.rf_result_overlay_enabled_var.get()
        assert other.rf_result_overlay_vars["excitatory_1d"].get()

        # Saving an unrelated RF preference cannot reset a peer's unchecked controls.
        window.rf_flip_y_var.set(True)
        window._commit(close=False)
        assert other.palette_var.get() == "Viridis"
        assert not other.flip_y_var.get()
        assert other.rf_result_overlay_enabled_var.get()
        assert other.rf_result_overlay_vars["excitatory_1d"].get()
        assert other._selected_unit_id_value() == 9

        window.sync_field_vars["rf_overlay"].set(True)
        window._commit(close=False)
        assert not other.rf_result_overlay_enabled_var.get()
        assert other.rf_result_overlay_vars["excitatory_1d"].get()
        window.sync_field_vars["rf_overlay_layers"].set(True)
        window.sync_field_vars["unit"].set(True)
        window._save()
        assert other._selected_unit_id_value() == 7
        assert other._unit_navigation_ids() == [7, 8, 9]
        assert not other.rf_result_overlay_vars["excitatory_1d"].get()
        assert load_viewer_settings(root._rfm_settings_path).sync_fields == ("rf_overlay", "rf_overlay_layers", "unit")
        # Redraw a reloaded document and join a fresh one with a local palette.
        other._reload_current_document()
        wait_for(other, lambda: not other._reload_active)
        assert app._selected_unit_id_value() == other._selected_unit_id_value() == 7
        assert not other.rf_result_overlay_enabled_var.get()
        assert other.settings.rf_result_overlay_layers == app.settings.rf_result_overlay_layers
        app.palette_var.set("Viridis")
        app._on_control_changed()
        late = app._open_json_window(app.data.path)
        try:
            if grouped:
                root._rfm_application.set_document_group(
                    app.workspace_document, [other.workspace_document, late.workspace_document])
            assert late.palette_var.get() == "Gray"
            app._toggle_rf_result_overlay(None)
            late.update()
            assert late.rf_result_overlay_enabled_var.get()
            assert set(native_overlay(late)) == {"rf-source-0-0", "rf-source-1-2"}
        finally:
            late.destroy()
    finally:
        other.destroy()


@pytest.mark.parametrize("polar", [False, True])
def test_overlay_master_switch_preserves_layers_and_results_view(app, polar):
    app.polar_layout_var.set(polar)
    draw(app, "rf")
    original = native_overlay(app)
    layers = app.settings.rf_result_overlay_layers
    app.rf_result_overlay_toggle.invoke()
    draw(app, "rf")
    assert not native_overlay(app)
    assert app.settings.rf_result_overlay_layers == layers
    draw(app, "results")
    assert native_overlay(app)
    app.rf_result_overlay_toggle.invoke()
    draw(app, "rf")
    assert native_overlay(app) == original


def test_legend_follows_drawn_bins_when_switching_units(app):
    source = app.results_pane.source
    mask = np.zeros((2, 2, 3), dtype=np.uint8)
    mask[0, :, 0] = 1  # Exactly matches unit 7's saved 1D stripe.
    write_result(source, ids=(7, 8), mask=mask)
    write_result(source, "1d", "inhibitory", ids=(8,))
    app.results_pane.cache.clear()
    app.rf_result_overlay_checks["inhibitory_2d"].invoke()
    app.rf_result_overlay_checks["inhibitory_1d"].invoke()
    canvas = app.canvases["rf"]

    for tab in ("rf", "results"):
        draw(app, tab)
        assert legend_labels(canvas) == ["Excitatory Overlap"]
    first_row = canvas.bbox("rf-result-legend")[1]

    app._set_selected_unit_id(8)
    draw(app, "rf")
    assert legend_labels(canvas) == ["Inhibitory 1D"]
    assert canvas.bbox("rf-result-legend")[1] == first_row

    app.rf_result_overlay_checks["inhibitory_1d"].invoke()
    for tab in ("rf", "results"):
        draw(app, tab)
        assert not canvas.find_withtag("rf-result-legend")


def test_pooled_display_bins_preserve_native_boundaries_without_false_overlap(app):
    source = app.results_pane.source
    mask = np.array([[[0, 0, 1], [0, 0, 0]], [[0, 0, 0], [0, 0, 0]]], dtype=np.uint8)
    write_result(source, ids=(7, 8), mask=mask)
    app.results_pane.cache.clear()
    app.x_bins_var.set(1)
    app.y_bins_var.set(1)
    draw(app, "rf")
    items = native_overlay(app)
    assert set(items) == {"rf-source-0-0", "rf-source-1-0", "rf-source-0-2"}
    assert {item[2] for item in items.values()} == {"#125e20", "#ab8200"}
    assert not app.canvases["rf"].find_withtag("rf-result-3")
    assert legend_labels(app.canvases["rf"]) == ["Excitatory 2D", "Excitatory 1D"]
    layout = app._canvas_layouts["rf"]
    for source, (_kind, coords, _outline, _fill, _width) in items.items():
        _, _, row, column = source.split("-")
        row, column = int(row), int(column)
        assert coords == pytest.approx([
            layout["x0"] + column * layout["grid_w"] / 3,
            layout["y0"] + row * layout["grid_h"] / 2,
            layout["x0"] + (column + 1) * layout["grid_w"] / 3,
            layout["y0"] + (row + 1) * layout["grid_h"] / 2,
        ])


def test_border_style_switches_between_native_cells_and_the_region_boundary(app):
    mask = np.zeros((2, 2, 3), dtype=np.uint8)
    mask[0, :, :2] = 1
    center = np.zeros_like(mask)
    center[0, 1, 0] = 1
    write_result(app.results_pane.source, ids=(7, 8), mask=mask, center=center)
    app.results_pane.cache.clear()
    app.rf_result_overlay_checks["excitatory_1d"].invoke()
    app.results_pane.dimension.set("2D")
    app.x_bins_var.set(1)
    app.y_bins_var.set(1)
    canvas = app.canvases["rf"]
    draw(app, "rf")
    assert [canvas.type(i) for i in canvas.find_withtag("rf-result-overlay")] == ["rectangle"] * 4

    app._show_settings()
    dialog = app._app_root._rfm_settings_window
    dialog.rf_result_overlay_style_var.set("Region outlines")
    dialog._save()
    for tab in ("rf", "results"):
        draw(app, tab)
        layout = app._canvas_layouts["rf"]
        left, top = layout["x0"], layout["y0"]
        right, bottom = left + 2 * layout["grid_w"] / 3, top + layout["grid_h"]
        items = canvas.find_withtag("rf-result-overlay")
        assert [canvas.type(i) for i in items] == ["line"] * 4
        np.testing.assert_allclose([canvas.coords(i) for i in items], [
            [left, top, right, top], [left, bottom, right, bottom],
            [left, top, left, bottom], [right, top, right, bottom],
        ])
        assert legend_labels(canvas) == ["Excitatory 2D"]
        assert all(canvas.itemcget(i, "fill") == "" for i in canvas.find_withtag("rf-result-legend")
                   if canvas.type(i) == "rectangle")
        assert bool(canvas.find_withtag("rf-center-2d")) == (tab == "results")
    app._set_selected_unit_id(8)
    draw(app, "rf")
    assert not canvas.find_withtag("rf-result-overlay")
    assert not legend_labels(canvas)


@pytest.mark.parametrize("polar", [False, True])
def test_thin_1d_region_borders_remain_visible_on_the_plot_frame(app, polar):
    stripe = np.array([[[1, 1, 1]], [[0, 0, 0]]], dtype=np.uint8)
    write_result(app.results_pane.source, "1d", ids=(7, 8), mask=stripe)
    app.results_pane.cache.clear()
    app.settings = replace(app.settings, rf_result_overlay_layers=("excitatory_1d",),
                           rf_result_overlay_style="Region outlines", rf_result_overlay_width=1)
    app.polar_layout_var.set(polar)
    draw(app, "rf")
    canvas = app.canvases["rf"]
    items = canvas.find_all()
    shape, color = ("oval", "#475467") if polar else ("rectangle", "#1f2937")
    frame = next(i for i in items if canvas.type(i) == shape and canvas.itemcget(i, "outline") == color)
    outlines = canvas.find_withtag("rf-result-overlay")
    assert outlines and all(items.index(i) > items.index(frame) for i in outlines)


@pytest.mark.parametrize("polar", [False, True])
def test_border_style_redraws_1d_runs_in_another_open_window(app, polar):
    stripe = np.array([[[1, 1, 0]], [[0, 0, 0]]], dtype=np.uint8)
    write_result(app.results_pane.source, "1d", ids=(7, 8), mask=stripe)
    app.rf_result_overlay_checks["excitatory_2d"].invoke()
    other = app._open_json_window(app.data.path)
    try:
        other.polar_layout_var.set(polar)
        draw(other, "rf")
        canvas = other.canvases["rf"]

        def shapes():
            return sorted(canvas.type(i) for i in canvas.find_withtag("rf-result-overlay"))

        bins = ["polygon" if polar else "rectangle"] * 4
        assert shapes() == bins
        for style, expected in (("Region outlines", ["arc", "arc", "line", "line"] if polar else ["line"] * 4),
                                ("Individual bins", bins)):
            app._app_root._rfm_active_viewer = app
            app._show_settings()
            dialog = app._app_root._rfm_settings_window
            dialog.rf_result_overlay_style_var.set(style)
            dialog._save()
            assert other.settings.rf_result_overlay_style == style
            wait_for(other, lambda: shapes() == expected)
            assert legend_labels(canvas) == ["Excitatory 1D"]
    finally:
        other.destroy()


def test_polar_detection_preview_outlines_follow_the_native_ring_and_keep_the_center(app):
    app.polar_layout_var.set(True)
    app.x_bins_var.set(1)
    app.y_bins_var.set(1)
    app.settings = replace(app.settings, rf_result_overlay_style="Region outlines")
    draw(app, "rf")
    flags = np.array([[1, 1, 1], [0, 0, 0]], dtype=np.uint8)
    app._rf_detection_overlay = (app.workspace_document.rf_selection(), flags, [(0, 1)])
    canvas = app.canvases["rf"]
    outer_radii = []
    for flip in (False, True):
        app.flip_y_var.set(flip)
        draw(app, "rf")
        items = canvas.find_withtag("rf-detection-overlay")
        arcs = [i for i in items if canvas.type(i) == "arc"]
        assert len(arcs) == 2
        assert sum(canvas.type(i) == "line" for i in items) == 2
        assert all(float(canvas.itemcget(i, "extent")) == pytest.approx(-270) for i in arcs)
        outer_radii.append(max(canvas.coords(i)[2] - canvas.coords(i)[0] for i in arcs) / 2)
        assert len(canvas.find_withtag("rf-detection-center")) == 1
    assert outer_radii[0] > outer_radii[1]


@pytest.mark.parametrize("from_welcome", [False, True], ids=["document", "welcome"])
def test_changing_border_style_outside_a_group_updates_its_late_joiners(app, from_welcome):
    member = app._open_json_window(app.data.path)
    partner = app._open_json_window(app.data.path)
    windows = [member, partner]
    try:
        select_sync_partners(member, [partner])
        owner = app
        if from_welcome:
            owner = gui.RFMViewer(master=app._app_root)
            windows.append(owner)
        app._app_root._rfm_active_viewer = owner
        owner._show_settings()
        dialog = app._app_root._rfm_settings_window
        dialog.rf_result_overlay_style_var.set("Region outlines")
        dialog._save()
        late = app._open_json_window(app.data.path)
        windows.append(late)
        late.workspace.assign(late, member.workspace.membership[member])
        assert all(viewer.settings.rf_result_overlay_style == "Region outlines" for viewer in windows)
    finally:
        for window in reversed(windows):
            window.destroy()


@pytest.mark.parametrize("polar", [False, True])
def test_flip_y_reverses_the_native_overlay_vertical_or_radial_order(app, polar):
    app.polar_layout_var.set(polar)
    app.x_bins_var.set(1)
    app.y_bins_var.set(1)
    order = []
    for flip in (False, True):
        app.flip_y_var.set(flip)
        draw(app, "rf")
        shapes = native_overlay(app)
        if polar:
            layout = app._canvas_layouts["rf"]
            distances = []
            for source in ("rf-source-0-0", "rf-source-1-0"):
                points = np.asarray(shapes[source][1]).reshape(-1, 2)
                distances.append(np.hypot(points[:, 0] - layout["cx"], points[:, 1] - layout["cy"]).mean())
            order.append(distances[0] > distances[1])
        else:
            order.append(shapes["rf-source-0-0"][1][1] < shapes["rf-source-1-0"][1][1])
    assert order == [True, False]


def test_inspector_is_on_demand_reusable_and_closes_with_document(app):
    inspector = app.inspector_window
    assert inspector.state() == "withdrawn"
    app.selected_cell = (0, 0, 0, 0)
    draw(app, "results")
    app._show_inspector()
    app.update()
    assert inspector.state() == "normal"
    assert app.focus_get().winfo_toplevel() is inspector
    notebook = next(widget for widget in inspector.winfo_children() if isinstance(widget, ttk.Notebook))
    assert notebook.index("current") == 1
    inspector.focus_get().event_generate("<Control-Tab>")
    inspector.update()
    assert notebook.index("current") == 0
    assert "7" in inspector.unit_label.cget("text")
    assert "bin" in inspector.response_label.cget("text")
    details = inspector.result_text.get("1.0", "end")
    assert "2D excitatory" in details and "1D excitatory" in details
    assert inspector.result_text.cget("state") == "disabled"
    app.tk.call(inspector.protocol("WM_DELETE_WINDOW"))
    assert inspector.state() == "withdrawn"
    app._show_inspector()
    assert app.inspector_window is inspector
    assert inspector.state() == "normal"
    with mock.patch.object(app, "_quit_if_no_windows"):
        app.destroy()
    assert not inspector.winfo_exists()


def test_plot_clicks_with_inspector_follow_platform_stacking(monkeypatch, request):
    platform = inspector_module.sys.platform
    if platform.startswith("linux"):
        # Xvfb also exercises the Windows policy. Aqua uses a document-owned inspector.
        monkeypatch.setattr(inspector_module, "sys", SimpleNamespace(platform="win32"))
    app = request.getfixturevalue("app")
    app.geometry("1120x720+0+0")
    app.polar_layout_var.set(False)
    app.x_bins_var.set(app.data.n_x)
    app.y_bins_var.set(app.data.n_y)
    draw(app, "rf")
    canvas = app.canvases["rf"]
    layout = app._canvas_layouts["rf"]
    x = canvas.winfo_rootx() + layout["x0"]
    y = int(canvas.winfo_rooty() + layout["y0"] + layout["cell_y"] / 2)
    left = int(x + layout["cell"] / 2)
    right = int(x + 1.5 * layout["cell"])

    inspector = app.inspector_window
    inspector.geometry(f"440x400+{(left + right) // 2}+{y - 75}")
    app._view_menu.invoke("Inspector…")
    app.update()
    assert inspector.winfo_ismapped() and app.grab_current() is None
    assert app.winfo_containing(right, y).winfo_toplevel() is inspector

    if platform == "darwin":
        assert str(inspector.transient()) == str(app.winfo_toplevel())
        clickable_cells = (left,)
    else:
        assert not inspector.transient()
        clickable_cells = (left, right)

    for column, screen_x in enumerate(clickable_cells):
        target = app.winfo_containing(screen_x, y)
        assert target is canvas
        coords = dict(x=screen_x - canvas.winfo_rootx(), y=y - canvas.winfo_rooty())
        target.event_generate("<ButtonPress-1>", **coords)
        target.event_generate("<ButtonRelease-1>", **coords)
        app.update()
        assert app.selected_cell[2:] == layout["x_groups"][column]
        assert str(app.data.cluster_id(app.unit_idx.get())) in inspector.unit_label.cget("text")
    assert inspector.winfo_ismapped()
    app._view_menu.invoke("Inspector…")
    app.update()
    assert app.winfo_containing(right, y).winfo_toplevel() is inspector


@pytest.mark.parametrize("polar", [False, True])
def test_results_show_saved_2d_centers_and_one_1d_marker_at_axis_edge(app, polar):
    app.polar_layout_var.set(polar)
    app.x_bins_var.set(1)
    app.y_bins_var.set(1)
    draw(app, "results")
    canvas = app.canvases["rf"]
    lines = canvas.find_withtag("rf-center-2d")
    triangles = canvas.find_withtag("rf-center-1d")
    assert len(lines) == 4  # One saved center with white and dark X strokes.
    assert len(triangles) == 1  # One saved 1-D center; broadcasting adds no centers.
    centers = []
    for item in lines:
        if canvas.itemcget(item, "fill") != "#1d1d1f":
            continue
        x0, y0, x1, y1 = canvas.coords(item)
        center = ((x0 + x1) / 2, (y0 + y1) / 2)
        if center not in centers:
            centers.append(center)
    layout = app._canvas_layouts["rf"]
    if not polar:
        overlays = native_overlay(app)
        for source in ("rf-source-1-2",):
            x0, y0, x1, y1 = overlays[source][1]
            expected = ((x0 + x1) / 2, (y0 + y1) / 2)
            assert any(np.allclose(center, expected, rtol=0, atol=1e-9) for center in centers)
        triangle = np.asarray(canvas.coords(triangles[0])).reshape(-1, 2)
        assert triangle[:, 1].min() > layout["y0"] + layout["grid_h"]
    else:
        overlays = native_overlay(app)
        for source, direction in (("rf-source-1-2", 1),):
            points = np.asarray(overlays[source][1]).reshape(-1, 2)
            radii = np.hypot(points[:, 0] - layout["cx"], points[:, 1] - layout["cy"])
            expected = (layout["cx"] + direction * (radii.min() + radii.max()) / 2, layout["cy"])
            assert any(np.allclose(center, expected) for center in centers)
        triangle = np.asarray(canvas.coords(triangles[0])).reshape(-1, 2)
        radii = np.hypot(triangle[:, 0] - layout["cx"], triangle[:, 1] - layout["cy"])
        all_points = np.concatenate([np.asarray(item[1]).reshape(-1, 2) for item in overlays.values()])
        outer = np.hypot(all_points[:, 0] - layout["cx"], all_points[:, 1] - layout["cy"]).max()
        assert radii.min() > outer
    draw(app, "rf")
    assert not canvas.find_withtag("rf-center-2d")
    assert not canvas.find_withtag("rf-center-1d")


def test_results_do_not_reuse_the_previous_units_mask_when_selected_unit_is_absent(app):
    draw(app, "results")
    assert app.canvases["rf"].find_withtag("rf-result-overlay")
    app._set_selected_unit_id(99)
    app._draw_active_tab(update_optional_views=False)
    canvas = app.canvases["rf"]
    assert not canvas.find_withtag("rf-result-overlay")
    assert not canvas.find_withtag("rf-center-2d")
    assert "rf" not in app._canvas_layouts
    texts = [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]
    assert "N/A" in texts
    app._set_selected_unit_id(7)
    draw(app, "results")
    assert canvas.find_withtag("rf-result-overlay")
