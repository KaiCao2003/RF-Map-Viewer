import json
import os
import time
from importlib import import_module
from threading import Event
from tkinter import filedialog
from unittest.mock import Mock

import numpy as np
import pytest

import rfmapping_gui as gui
from addon_test_support import install_test_tools, release_package
from gui_test_support import current_rf_payload, tk_test_root
from rfmapping_viewer.addon_api import WorkspaceEvent, WorkspaceEventKind as EventKind
from rfmapping_viewer.rf_model import RFMappingData
from rfmapping_viewer.settings import ViewerSettings, save_viewer_settings


def make_source(tmp_path):
    x, y = np.arange(-165, 180, 30), np.arange(7)
    xx, yy = np.meshgrid(x, y)
    p = (100 + xx // 10 + yy).astype(int)
    profile = np.exp(-0.5 * (((xx - 15) / 40)**2 + ((yy - 2) / 1.1)**2))
    rates = np.stack([np.full_like(profile, 3), 3 + 12 * profile, 3 + 12 * profile], axis=-1)
    counts = np.rint(rates * p[..., None] * np.array([.05, .05, .1])).astype(int)
    all_counts = np.stack([counts, counts // 2])
    payload = current_rf_payload(dict(unitsSpikeCounts=all_counts.tolist(), unitsSpikeCountsSize=list(all_counts.shape),
                                      unitPool=[13, 72], xPositions=x.tolist(), yPositions=y.tolist(),
                                      timeBinEdges=[-.05, 0., .05, .15]), presentation_counts=p.tolist())
    path = tmp_path / "regular_unitsSpikeCounts_260101_1.rfmap"
    path.write_text(json.dumps(payload))
    return path


def test_release_package_reuses_baseline_methods_and_protects_source(tmp_path):
    from RF.rflocate import RFMap, RFMapList, asrfmap, detect_rf, load_rf, smooth_rf_maps

    path = make_source(tmp_path)
    data = RFMappingData(path)
    store = install_test_tools(tmp_path, "detect_rf")
    module = store.module("detect_rf")
    analysis = import_module(module.__name__ + ".analysis")
    source = data.rf_map_by_unit_id(13).sum(0., .15)
    hz = source.spike_counts[..., 0] / (source.presentation_counts * .15)
    for reference in ("global", "bottom_row"):
        for polarity, sigma in (("excitatory", 1.8), ("inhibitory", -1.)):
            result = analysis.detect(source, 360., reference, polarity, abs(sigma), 2)
            expected = detect_rf(asrfmap(hz), sigma=sigma, reference=reference, drop_bins=2, wrap_x=True)
            np.testing.assert_array_equal(result.mask_2d, expected.mask_2d)
            np.testing.assert_array_equal(result.center_2d, expected.center_2d)
            assert result.manifest["time_range_s"] == [0., .15]
            assert result.manifest["source_path"] == str(path)
    rate = RFMap(0, 13, hz[..., None], source.x_positions, source.y_positions, source.time_bin_edges_s,
                 source.presentation_counts, {"responseUnits": "Hz", "responseNormalization": "presentation_count_time"}, path)
    smoothed = analysis.detect(source, 360., "bottom_row", "excitatory", 1.8, 2, smooth=True)
    expected = detect_rf(smooth_rf_maps(RFMapList([rate], path))[0], sigma=1.8, reference="bottom_row", drop_bins=2, wrap_x=True)
    np.testing.assert_array_equal(smoothed.mask_2d, expected.mask_2d)
    assert smoothed.manifest["spatial_preprocessing"]["iterations"] == 1
    before = path.read_bytes()
    target = tmp_path / "my-result.npz"
    analysis.save_as(result, target, path)
    assert load_rf(target).cache_key == result.cache_key
    other = tmp_path / "input.npz"
    np.savez(other, counts=[1, 2])
    linked = tmp_path / "source-hardlink.npz"
    os.link(path, linked)
    for protected in (path, linked, other):
        original = protected.read_bytes()
        with pytest.raises(ValueError):
            analysis.save_as(result, protected, path)
        assert protected.read_bytes() == original
    assert path.read_bytes() == before
    data.close()


def test_context_follows_synced_units_after_dispatch_and_ignores_display_only_edits(tmp_path):
    module = install_test_tools(tmp_path, "detect_rf").module("detect_rf")
    host, source, peer, window = Mock(), object(), object(), Mock()
    session = module.activate_workspace(host)
    session.windows[peer] = window
    session.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, source, frozenset({"palette"})))
    host.root.after_idle.assert_not_called()
    session.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, source, frozenset({"unit"})))
    session.on_workspace_event(WorkspaceEvent(EventKind.UNITS_CHANGED, None))
    host.root.after_idle.assert_called_once()
    window.refresh_context.assert_not_called()
    host.root.after_idle.call_args.args[0]()
    window.refresh_context.assert_called_once()
    session.close()


def test_document_command_overlay_overlap_save_and_reopen(tmp_path, monkeypatch):
    tk_test_root()
    path = make_source(tmp_path)
    source_bytes = path.read_bytes()
    settings = tmp_path / "settings.json"
    save_viewer_settings(ViewerSettings(auto_update=False, auto_load_probe_layout=False, auto_load_tuning_curve=False,
                                        rf_filter_units_with_zero_bins=False), settings)
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: settings)
    monkeypatch.setattr(gui, "record_recent_document", lambda path: None)
    monkeypatch.setattr(gui, "list_recent_documents", lambda: [])
    app = gui.RFMViewer(RFMappingData(path))
    app.update()
    try:
        host = app._app_root._rfm_application
        host.addons.install(*release_package("detect_rf"))
        host.addons_changed()
        app.range_start_ms_var.set("0")
        app.range_end_ms_var.set("150")
        app.rf_subtract_var.set(False)
        window = host.addon_runtime.open_command("detect_rf")
        canvas = app.canvases["rf"]
        masks = []
        for method in ("Whole-map baseline", "Bottom two rows", "2D Gaussian"):
            window.method.set(method)
            window.show_method()
            window.detect_button.invoke()
            deadline = time.monotonic() + 12
            while window.job is not None and time.monotonic() < deadline:
                app.update()
                time.sleep(.005)
            assert window.key in window.results, window.status.get()
            masks.append(window.results[window.key].for_unit(13))
        window.overlap.set(True)
        window.present()
        for polar in (False, True):
            app.polar_layout_var.set(polar)
            app._draw_rf()
            assert len(canvas.find_withtag("rf-detection-overlay")) == masks[-1].sum() > 0
            assert len(canvas.find_withtag("rf-detection-2")) == np.logical_and.reduce(masks).sum() > 0
            assert len(canvas.find_withtag("rf-detection-center")) == 1
        target = tmp_path / "chosen-name.npz"
        monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **kwargs: str(target))
        window.save_button.invoke()
        assert target.is_file() and path.read_bytes() == source_bytes
        window.destroy()
        assert app._rf_detection_overlay is None
        window = host.addon_runtime.open_command("detect_rf")
        monkeypatch.setattr(filedialog, "askopenfilename", lambda **kwargs: str(target))
        window.open_button.invoke()
        assert window.key == "gaussian" and window.selection.unit_id == 13
        assert np.array_equal(window.results["gaussian"].for_unit(13), masks[-1])
        app.range_end_ms_var.set("50")
        window.refresh_context()
        assert not window.results and window.save_button.instate(["disabled"])
        app._draw_rf()
        assert not canvas.find_withtag("rf-detection-overlay")
        window.open_button.invoke()
        assert not window.results
        assert "0–150 ms" in window.status.get()
        # A worker finishing after navigation must never paint or save another unit's result.
        started, release = Event(), Event()
        ui = import_module(type(window).__module__)
        original = ui.detect

        def delayed(*args):
            started.set()
            assert release.wait(5)
            return original(*args)

        monkeypatch.setattr(ui, "detect", delayed)
        window.detect_button.invoke()
        assert started.wait(2)
        app._set_workspace_unit(72)
        window.refresh_context()
        release.set()
        deadline = time.monotonic() + 5
        while window.job is not None and time.monotonic() < deadline:
            app.update()
            time.sleep(.005)
        assert window.selection.unit_id == 72 and not window.results
        assert app._rf_detection_overlay is None and window.save_button.instate(["disabled"])
        app.rf_subtract_var.set(True)
        window.refresh_context()
        assert window.detect_button.instate(["disabled"])
        assert "subtraction" in window.context_text.get()
        window.destroy()
    finally:
        if not app._app_root._rfm_quitting:
            app._quit_application()


def test_native_window_publishes_only_current_selection_and_clears_overlay(tmp_path, monkeypatch):
    from rfmapping_viewer.native_detection import NativeDetectionWindow

    tk_test_root()
    path = make_source(tmp_path)
    settings = tmp_path / "settings.json"
    save_viewer_settings(ViewerSettings(auto_update=False), settings)
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: settings)
    monkeypatch.setattr(gui, "record_recent_document", lambda path: None)
    monkeypatch.setattr(gui, "list_recent_documents", lambda: [])
    app = gui.RFMViewer(gui.RFMappingData(path))
    try:
        bridge = NativeDetectionWindow(app, tmp_path)
        app.update()
        host = app._app_root._rfm_application
        host.addons.install(*release_package("detect_rf"))
        host.addons_changed()
        monkeypatch.setattr(gui.messagebox, "showerror", lambda title, message, **kwargs: pytest.fail(message))
        selection = {"revision": "first", "unitID": 13, "startMS": 0, "endMS": 150, "subtraction": False}
        selection_file = tmp_path / "selection.json"
        selection_file.write_text(json.dumps(selection))
        bridge.open()
        app.update()
        assert bridge.window.winfo_viewable()
        assert not app.workspace.winfo_viewable()
        doc = app.workspace_document
        mask = np.zeros((app.data.n_y, app.data.n_x), dtype=bool)
        mask[0, 0] = True
        doc.set_rf_overlay(doc.rf_selection(), mask, mask, mask)
        preview = json.loads((tmp_path / "preview.json").read_text())
        assert preview["revision"] == "first" and preview["unitID"] == 13
        assert preview["cells"] == [{"y": 0, "x": 0, "overlap": True, "center": True}]
        doc.clear_rf_overlay()
        assert json.loads((tmp_path / "preview.json").read_text())["unitID"] is None
        selection_file.write_text(json.dumps({**selection, "revision": "second", "unitID": 72}))
        bridge.read_selection()
        assert doc.rf_selection().unit_id == 72
        assert bridge.window.selection.unit_id == 72
    finally:
        app.destroy()
