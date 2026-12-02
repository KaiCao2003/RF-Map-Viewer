"""Document tabs share a native window while retaining each viewer's state."""

import json
import time
from unittest import mock

import pytest

import rfmapping_gui as gui
from gui_test_support import base_payload, tk_test_root
from rfmapping_viewer.settings import load_viewer_settings


@pytest.fixture
def viewer(tmp_path, monkeypatch):
    tk_test_root()
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(gui, "record_recent_document", lambda path: None)
    monkeypatch.setattr(gui, "list_recent_documents", lambda: [])
    for filename in ("one.json", "two.json", "three.json", "four.json"):
        (tmp_path / filename).write_text(json.dumps(base_payload()))
    first = gui.RFMViewer(gui.RFMappingData(tmp_path / "one.json"))
    first.update()
    yield first
    if not first._app_root._rfm_quitting:
        first._quit_application()


def enable_tabs(viewer):
    viewer._show_settings()
    settings = viewer._app_root._rfm_settings_window
    settings.open_files_in_tabs_var.set(True)
    settings._save()
    assert load_viewer_settings(viewer._app_root._rfm_settings_path).open_files_in_tabs


def key(widget, chord):
    widget.focus_force()
    widget.update()
    widget.event_generate(chord)
    widget.update()


def test_open_group_recolor_switch_and_close(viewer, tmp_path):
    other = viewer._open_json_window(tmp_path / "four.json")
    assert other.winfo_toplevel() is not viewer.winfo_toplevel()
    viewer.workspace.select(viewer)
    enable_tabs(viewer)
    viewer._on_macos_open_documents(str(tmp_path / "two.json"), str(tmp_path / "three.json"))
    space = viewer.workspace
    viewer.update()
    first, second, third = space.pages
    assert space.active is third
    assert space.bar.winfo_viewable()
    assert second.winfo_toplevel() is first.winfo_toplevel()
    assert sum(page.winfo_ismapped() for page in space.pages) == 1
    assert viewer._app_root._rfm_application.current_viewer() is third

    space.select(first)
    first._select_tab_key("delay")
    space._populate_menu()
    space.tab_menu.invoke("New Group…")
    viewer.update()
    if viewer.tk.call("tk", "windowingsystem") == "aqua":
        editor = space.group_editor
        editor.name.setStringValue_("Baseline")
        editor.popover.performClose_(None)
        deadline = time.monotonic() + 3
        while first not in space.membership and time.monotonic() < deadline:
            viewer.update()
            time.sleep(.01)
    else:
        name = space.group_editor.focus_get()
        name.insert(0, "Baseline")
        name.event_generate("<Return>")
        viewer.update()
    group = space.membership[first]
    space.select(third)
    space._populate_menu()
    choices = space.tab_menu.nametowidget(space.tab_menu.entrycget("Move to Group", "menu"))
    choices.invoke("Baseline")
    space._populate_menu()
    colors = space.tab_menu.nametowidget(space.tab_menu.entrycget("Group Color", "menu"))
    colors.invoke("Purple")
    assert space.pages == [first, third, second]
    assert space.membership == {first: group, third: group} and group.color == "Purple"
    assert all("window_sync" not in doc.addon_toolbar_buttons for doc in space.pages)
    assert space._tab_label(first, full=True) == f"Baseline · {first.data.path}"

    key(third.notebook, "<Control-KeyPress-9>")
    assert space.active is second
    assert second._active_tab_key() != "delay"
    key(second.notebook, "<Control-Tab>")
    assert space.active is first and first._active_tab_key() == "delay"
    key(first.notebook, "<Control-Shift-Tab>")
    assert space.active is second
    key(second.notebook, "<Control-KeyPress-2>")
    assert space.active is third
    key(third.canvases["rf"], "<Control-w>")
    assert space.pages == [first, second] and space.active is second
    assert first._active_tab_key() == "delay"
    assert other.winfo_exists()
    with mock.patch.object(second, "_confirm_adn_close", return_value=False):
        space.request_close()
    assert space.pages == [first, second]
    space.request_close()
    assert not space.winfo_exists() and other.winfo_exists()


def test_background_tabs_keep_focus_and_discard_failed_open(viewer, tmp_path):
    enable_tabs(viewer)
    space = viewer.workspace
    with mock.patch.object(gui, "ASYNC_DOCUMENT_LOAD_BYTES", 0):
        pending = viewer._open_json_window(tmp_path / "two.json")
        pending._on_macos_open_documents(str(tmp_path / "two.json"))
        pending._open_document_path(tmp_path / "three.json")
        assert len(space.pages) == 3
        space.select(viewer)
        deadline = time.monotonic() + 15
        while not all(doc._viewer_ready for doc in space.pages) and time.monotonic() < deadline:
            viewer.update()
            time.sleep(.01)
        assert all(doc._viewer_ready for doc in space.pages)
        assert [doc.data.path.name for doc in space.pages] == ["one.json", "two.json", "three.json"]
        assert space.active is viewer
        bad = tmp_path / "bad.json"
        bad.write_text("bad RF")
        with mock.patch.object(gui.messagebox, "showerror") as error:
            failed = viewer._open_json_window(bad)
            deadline = time.monotonic() + 15
            while failed.winfo_exists() and time.monotonic() < deadline:
                viewer.update()
                time.sleep(.01)
            error.assert_called_once()
        assert len(space.pages) == 3
        assert space.active._viewer_ready


def test_general_open_choice_supports_click_and_keyboard_and_saves(viewer):
    viewer._show_settings()
    dialog = viewer._app_root._rfm_settings_window
    dialog.geometry("720x640")
    dialog.update()
    mode = dialog.open_mode_selector
    assert mode.index("current") == 0
    y = mode.winfo_height() // 2
    x = mode.winfo_width() * 3 // 4
    assert mode.index(f"@{x},{y}") == 1
    assert dialog.winfo_containing(mode.winfo_rootx() + x, mode.winfo_rooty() + y) is mode
    mode.event_generate("<ButtonPress-1>", x=x, y=y)
    mode.event_generate("<ButtonRelease-1>", x=x, y=y)
    dialog.update()
    assert mode.index("current") == 1 and dialog.open_files_in_tabs_var.get()
    mode.focus_force()
    mode.event_generate("<Left>")
    dialog.update()
    assert mode.index("current") == 0 and not dialog.open_files_in_tabs_var.get()
    mode.event_generate("<Right>")
    dialog.update()
    popup = dialog.initial_view_menu.nametowidget(dialog.initial_view_menu.cget("menu"))
    popup.invoke("RF Results")
    dialog._save()
    saved = load_viewer_settings(viewer._app_root._rfm_settings_path)
    assert saved.open_files_in_tabs and saved.default_viewer_tab == "results"


def test_window_close_releases_last_document(viewer):
    root = viewer._app_root
    viewer.workspace.request_close()
    assert root._rfm_viewer_windows == []
    assert root._rfm_quitting == (gui.sys.platform != "darwin")


def test_workspace_chrome_routes_shortcuts_and_settings_to_selected_tab(viewer, tmp_path):
    enable_tabs(viewer)
    second = viewer._open_json_window(tmp_path / "two.json")
    third = viewer._open_json_window(tmp_path / "three.json")
    space = viewer.workspace
    space.select(viewer)
    viewer._show_settings()
    settings = viewer._app_root._rfm_settings_window
    settings.update()
    aqua = space.tk.call("tk", "windowingsystem") == "aqua"
    close = "<Command-w>" if aqua else "<Control-w>"
    for chrome, remaining in ((space.bar, [second, third]), (space, [third])):
        # Settings takes the native key window when it opens. Return keyboard
        # focus to the document just as clicking its tab strip would.
        if aqua:
            from rfmapping_viewer.tk_support import macos_window

            macos_window(space).makeKeyAndOrderFront_(None)
        key(chrome, close)
        assert space.pages == remaining
        assert space.active is settings.owner is remaining[0]


def test_chrome_strip_close_collapse_drag_and_explicit_new_tab(viewer, tmp_path):
    from rfmapping_viewer.document_tabs import TabGroup

    space = viewer.workspace
    with mock.patch.object(gui.filedialog, "askopenfilename", return_value=str(tmp_path / "two.json")):
        key(viewer.notebook, "<Control-t>")
    first, second = space.pages
    third = viewer._open_json_window(tmp_path / "three.json", in_tab=True)
    group = TabGroup("Experiment", "Blue")
    space.assign(first, group)
    space.assign(second, group)
    space.select(second)
    viewer.update()

    def point(kind, target):
        _, _, x1, y1, x2, y2 = next(region for region in space.bar.hit_regions
                                    if region[0] == kind and region[1] is target)
        return {"x": (x1 + x2) // 2, "y": (y1 + y2) // 2}

    def click(kind, target):
        pos = point(kind, target)
        space.bar.event_generate("<ButtonPress-1>", **pos)
        space.bar.event_generate("<ButtonRelease-1>", **pos)
        viewer.update()

    click("group", group)
    assert group.collapsed and space.active is third
    assert all(r[1] is not first for r in space.bar.hit_regions)
    key(third.notebook, "<Control-KeyPress-1>")
    assert not group.collapsed and space.active is first
    start, end = point("tab", third), point("tab", second)
    space.bar.event_generate("<ButtonPress-1>", **start)
    space.bar.event_generate("<B1-Motion>", **end)
    space.bar.event_generate("<ButtonRelease-1>", **end)
    viewer.update()
    assert space.pages == [first, third, second] and space.membership[third] is group
    click("close", first)
    assert space.pages == [third, second]
    with mock.patch.object(gui.filedialog, "askopenfilename", return_value=str(tmp_path / "four.json")):
        click("new", None)
    assert len(space.pages) == 3 and space.active.document_path.name == "four.json"


def test_independent_tool_inherits_shared_control_styles(viewer):
    from tkinter import ttk

    tool = gui.tk.Toplevel(viewer._app_root)
    try:
        plain = ttk.Entry(tool)
        plain.pack()
        plain.insert(0, "threshold")
        style = ttk.Style(tool)
        roles = viewer.workspace_styles
        for base, role in (("TButton", roles.button), ("TEntry", roles.entry),
                           ("TCombobox", roles.combo), ("TSpinbox", roles.spin),
                           ("TMenubutton", roles.popup), ("Treeview", roles.tree)):
            assert style.layout(base) == style.layout(role)
        assert plain.get() == "threshold"
    finally:
        tool.destroy()
