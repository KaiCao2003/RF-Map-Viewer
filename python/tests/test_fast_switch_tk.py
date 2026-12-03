"""Use installed release packages, open RF documents and native tab actions."""

import json
import time

import pytest

import rfmapping_gui as gui
from addon_test_support import release_package
from gui_test_support import base_payload, tk_test_root
from rfmapping_viewer.settings import ViewerSettings, save_viewer_settings


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    tk_test_root()
    settings = tmp_path / "settings.json"
    save_viewer_settings(ViewerSettings(auto_update=False, auto_load_probe_layout=False,
                                        auto_load_tuning_curve=False, rf_filter_units_with_zero_bins=False), settings)
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: settings)
    monkeypatch.setattr(gui, "record_recent_document", lambda path: None)
    monkeypatch.setattr(gui, "list_recent_documents", lambda: [])
    for name, ids, lum in (("map_ON", [42, 81], 1), ("map_OFF", [42, 81], 0),
                           ("single_ON", [42, 81], 1), ("single_OFF", [42], 0), ("other", [42, 81], .5)):
        payload = base_payload()
        payload["unitsSpikeCounts"] *= len(ids)
        payload["unitsSpikeCountsSize"][0] = len(ids)
        payload.update(unitPool=ids, lum=lum)
        (tmp_path / (name + ".json")).write_text(json.dumps(payload))
    first = gui.RFMViewer(gui.RFMappingData(tmp_path / "map_ON.json"))
    first.update()
    yield first
    if not first._app_root._rfm_quitting:
        first._quit_application()


def install(app, key):
    app.addons.install(*release_package(key))
    app.addons_changed()


def fast_key(doc):
    widget = doc.canvases["rf"]
    modifier = "Command" if widget.tk.call("tk", "windowingsystem") == "aqua" else "Control"
    widget.focus_force()
    widget.update()
    widget.event_generate(f"<{modifier}-KeyPress-j>")
    widget.update()


def test_live_toolbar_switch_keyboard_and_duplicate_views(workspace, tmp_path):
    on = workspace
    app = on._app_root._rfm_application
    off = on._open_json_window(tmp_path / "map_OFF.json", in_tab=True)
    on.workspace.select(on)
    assert "fast_switch" not in on.addon_toolbar_buttons
    install(app, "fast_switch")

    on._step_unit(1)
    assert off._selected_unit_id_value() == 42
    assert on.addon_toolbar_buttons["fast_switch"].cget("text") == "Switch to OFF"
    on.addon_toolbar_buttons["fast_switch"].invoke()
    on.update()
    assert app.current_viewer() is off and off._selected_unit_id_value() == 81
    fast_key(off)
    assert app.current_viewer() is on

    duplicate = on._open_json_window(tmp_path / "map_OFF.json", in_tab=True)
    on.workspace.select(on)
    on.update()
    assert on.addon_toolbar_buttons["fast_switch"].instate(["disabled"])
    assert "Multiple" in on.addon_status_label.cget("text")
    duplicate.destroy()
    on.update()
    assert not on.addon_toolbar_buttons["fast_switch"].instate(["disabled"])

    app.addons.remove(app.addons.installed()["fast_switch"])
    app.addons_changed()
    assert "fast_switch" not in off.addon_toolbar_buttons
    fast_key(on)
    assert app.current_viewer() is on
    install(app, "fast_switch")
    fast_key(on)
    assert app.current_viewer() is off


def test_source_cluster_controls_availability(workspace, tmp_path):
    first = workspace._open_json_window(tmp_path / "single_ON.json", in_tab=True)
    off = workspace._open_json_window(tmp_path / "single_OFF.json", in_tab=True)
    first.workspace.select(first)
    app = first._app_root._rfm_application
    install(app, "fast_switch")
    button = first.addon_toolbar_buttons["fast_switch"]
    assert not button.instate(["disabled"])
    first._step_unit(1)
    first.update()
    assert button.instate(["disabled"])
    assert "81" in first.addon_status_label.cget("text")
    assert app.current_viewer() is first and off._selected_unit_id_value() == 42
    first._step_unit(-1)
    first.update()
    assert not button.instate(["disabled"])


def test_cross_window_tab_group_drives_both_addons(workspace, tmp_path):
    on = workspace
    spare = on._open_json_window(tmp_path / "other.json", in_tab=True)
    off = on._open_json_window(tmp_path / "map_OFF.json")
    assert on.workspace is not off.workspace
    app = on._app_root._rfm_application
    install(app, "fast_switch")
    on.workspace.select(on)
    on.update()
    assert on.addon_toolbar_buttons["fast_switch"].instate(["disabled"])

    # Create and recolor a group using the same menu and editor the user sees.
    window = on.workspace
    window._populate_menu()
    window.tab_menu.invoke("New Group…")
    on.update()
    if on.tk.call("tk", "windowingsystem") == "aqua":
        editor = window.group_editor
        editor.name.setStringValue_("Compare")
        editor.popover.performClose_(None)
        deadline = time.monotonic() + 3
        while on not in window.membership and time.monotonic() < deadline:
            on.update()
            time.sleep(.01)
    else:
        name = window.group_editor.focus_get()
        name.insert(0, "Compare")
        name.event_generate("<Return>")
        on.update()
    tab_group = window.membership[on]
    window._populate_menu()
    colors = window.tab_menu.nametowidget(window.tab_menu.entrycget("Group Color", "menu"))
    colors.invoke("Purple")
    off.workspace.select(off)
    off.workspace._populate_menu()
    choices = off.workspace.tab_menu.nametowidget(off.workspace.tab_menu.entrycget("Move to Group", "menu"))
    choices.invoke("Compare")
    on.update()
    assert off.workspace.membership[off] is tab_group and tab_group.color == "Purple"

    on._step_unit(1)
    on.addon_toolbar_buttons["fast_switch"].invoke()
    on.update()
    assert app.current_viewer() is off and off._selected_unit_id_value() == 81
    install(app, "window_sync")
    off._step_unit(-1)
    on.update()
    assert on._selected_unit_id_value() == 42 and spare._selected_unit_id_value() == 42

    # Add the remaining tab through Window Sync. The tab strip must show the same group.
    picker = off.nametowidget(off.addon_toolbar_buttons["window_sync"].invoke())
    picker.update()
    rows = {doc: row for row, doc in picker.documents.items()}
    assert rows[on.workspace_document] in picker.tree.selection()
    x, y, width, height = picker.tree.bbox(rows[spare.workspace_document], "file")
    modifier = "Command" if picker.tk.call("tk", "windowingsystem") == "aqua" else "Control"
    picker.tree.event_generate(f"<{modifier}-Button-1>", x=x + width // 2, y=y + height // 2)
    picker.update()
    picker.apply_button.invoke()
    on.update()
    assert window.membership[spare] is tab_group
    on._step_unit(1)
    assert [doc._selected_unit_id_value() for doc in (on, off, spare)] == [81, 81, 81]
    app.addons.remove(app.addons.installed()["window_sync"])
    app.addons_changed()
    assert window.membership[spare] is off.workspace.membership[off] is tab_group
    fast_key(off)
    assert app.current_viewer() is on
