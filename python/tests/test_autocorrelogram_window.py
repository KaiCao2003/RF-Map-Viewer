import threading
import time
import weakref
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from addons.acg import activate_workspace, window as acg
from gui_test_support import tk_test_root
from rfmapping_viewer.workspace_events import WorkspaceEvent, WorkspaceEventKind as EventKind
from rfmapping_viewer.tk_support import TK_AVAILABLE, tk
from test_autocorrelogram import write_oe_session, write_sorter


class Document:
    def __init__(self):
        self.path = Path("/recordings/m20/260922/260922_1/data/ProbeB/unit.rfmap")
        self.selected_unit_id = 7
        self.visible = {7, 9, 11}

    def can_select_unit(self, unit):
        return unit in self.visible

    def select_visible_unit(self, unit):
        if not self.can_select_unit(unit):
            return False
        self.selected_unit_id = unit
        return True


@pytest.fixture
def workspace(monkeypatch):
    if not TK_AVAILABLE:
        pytest.skip("Tk is unavailable")
    try:
        root = tk_test_root()
    except tk.TclError as error:
        pytest.skip(str(error))
    monkeypatch.setattr(tk, "_default_root", root)
    callback_error = Mock()
    monkeypatch.setattr(root, "report_callback_exception", callback_error)
    doc = Document()
    snapshot = SimpleNamespace(probe_name="ProbeB")
    doc.recording_context = lambda: snapshot
    host = SimpleNamespace(root=root, active_workspace_document=lambda: doc)
    session = activate_workspace(host)
    yield session, doc, snapshot
    session.close()
    callback_error.assert_not_called()


def wait_for(root, predicate):
    deadline = time.monotonic() + 10
    while not predicate() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.005)
    assert predicate()


def linked_recording(tmp_path, doc):
    outer = tmp_path / "m20" / "260922" / "260922_2"
    raw = write_oe_session(outer / "260922", probe="B")
    sorter = write_sorter(outer / "kilosort" / "ProbeB" / "kilosort_2",
                          [20, 40, 60, 80, 100, 120], [11, 7, 9, 7, 9, 11])
    doc.path = outer / "data" / "rfmapping" / "ProbeB" / "regular" / "unit.rfmap"
    return raw, sorter


def test_synced_selection_discards_outdated_work_and_exports_current_unit(workspace, monkeypatch, tmp_path):
    from PIL import Image
    import pandas as pd

    session, doc, _ = workspace
    raw, sorter = linked_recording(tmp_path, doc)
    root = session.host.root
    release = threading.Event()
    calls = []

    def compute(session_dir, sort_dir, unit, bin_size, window_size):
        calls.append((session_dir, sort_dir, unit, bin_size, window_size))
        assert threading.current_thread() is not threading.main_thread()
        if unit == 7:
            assert release.wait(8)
        return pd.Series([1., 0., 1.], index=[-0.001, 0., 0.001], name=unit)

    monkeypatch.setattr(acg, "compute_autocorrelogram", compute)
    window = session.open_tool()
    try:
        wait_for(root, lambda: len(calls) == 1)
        session.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, doc, frozenset({"palette"})))
        assert session._refresh_after is None
        for unit in (9, 11):
            # The sync add-on applies the selection to our document after this event.
            session.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, object(), frozenset({"unit"})))
            doc.selected_unit_id = unit
            root.update_idletasks()
        assert window.save_button.instate(["disabled"])
        assert "Unit 11" in window.heading.cget("text")
    finally:
        release.set()
    wait_for(root, lambda: not window.save_button.instate(["disabled"]))
    assert calls == [(raw, sorter, unit, .001, .05) for unit in (7, 11)]
    canvas = window._canvas
    assert session.open_tool() is window
    assert window._canvas is canvas
    assert window.sort_dir == sorter

    output = tmp_path / "unit11.png"
    dialog = Mock(return_value=str(output))
    monkeypatch.setattr(acg.filedialog, "asksaveasfilename", dialog)
    window.save_button.invoke()
    assert "unit11" in dialog.call_args.kwargs["initialfile"]
    with Image.open(output) as image:
        assert image.convert("RGBA").getpixel((0, 0)) == (255, 255, 255, 255)
    stale_output = tmp_path / "stale.png"

    def invalidate_during_dialog(**kwargs):
        doc.visible.remove(11)
        session.on_workspace_event(WorkspaceEvent(EventKind.UNITS_CHANGED, None))
        return str(stale_output)

    monkeypatch.setattr(acg.filedialog, "asksaveasfilename", invalidate_during_dialog)
    window.save_button.invoke()
    root.update_idletasks()
    assert not stale_output.exists()
    assert window._canvas is None
    assert window.save_button.instate(["disabled"])
    assert "available" in window.notice.cget("text")
    session.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, doc))
    assert not window.winfo_exists()
    assert not session.windows


def test_choose_source_for_detached_map_and_close_during_load(workspace, monkeypatch, tmp_path):
    session, doc, snapshot = workspace
    doc.path = tmp_path / "copy.rfmap"
    snapshot.probe_name = None
    compute = Mock(side_effect=FileNotFoundError("Missing spike file"))
    monkeypatch.setattr(acg, "compute_autocorrelogram", compute)
    window = session.open_tool()
    root = session.host.root
    assert window.choose_button.winfo_manager()
    assert window.save_button.instate(["disabled"])
    raw = write_oe_session(tmp_path / "acquisition" / "arbitrary session")
    sorter = write_sorter(tmp_path / "offline" / "sorted", [100, 300], [7, 7])
    choose = Mock(side_effect=[str(raw), str(sorter)])
    monkeypatch.setattr(acg.filedialog, "askdirectory", choose)
    window.choose_button.invoke()
    wait_for(root, lambda: "Missing spike file" in window.notice.cget("text"))
    assert choose.call_count == 2
    compute.assert_called_once_with(raw, sorter, 7, .001, .05)
    assert window.save_button.instate(["disabled"])
    release = threading.Event()
    monkeypatch.setattr(acg, "compute_autocorrelogram", lambda *_: release.wait(8))
    try:
        window.refresh(force=True)
        pending = window._poll_after
        session.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, doc))
        assert pending not in root.tk.call("after", "info")
        root.update()
    finally:
        release.set()


def test_welcome_utilities_opens_standalone_acg_and_plots_selected_cluster(tmp_path, monkeypatch):
    import numpy as np
    import rfmapping_gui as gui
    from addon_test_support import install_test_tools

    recording = write_oe_session(tmp_path / "acquisitions" / "morning recording")
    first_sort = write_sorter(tmp_path / "curated" / "first pass", [0, 120], [5, 5])
    second_sort = write_sorter(tmp_path / "different parent" / "manually curated",
                               [0, 40, 120, 240], [41, 9, 41, 41])

    tk_test_root()
    install_test_tools(tmp_path, "acg")
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(gui, "list_recent_documents", lambda: [])
    monkeypatch.setattr(gui.messagebox, "showinfo", Mock())
    monkeypatch.setattr(gui.messagebox, "showerror", Mock())
    choose = Mock(side_effect=[str(recording), str(first_sort), str(second_sort)])
    monkeypatch.setattr(gui.filedialog, "askdirectory", choose)
    welcome = gui.RFMViewer()
    application = welcome._app_root._rfm_application
    try:
        assert welcome._startup_chooser_frame is not None
        assert application.active_workspace_document() is None
        menu = welcome._menu
        if gui.sys.platform == "darwin":
            menu = menu.nametowidget(menu.entrycget("RF Map Viewer", "menu"))
        utilities = menu.nametowidget(menu.entrycget("Utilities", "menu"))
        command = "Autocorrelogram (ACG)…"
        window = welcome.nametowidget(utilities.invoke(command))
        wait_for(welcome, window.choose_button.winfo_viewable)
        assert window.save_button.instate(["disabled"])
        window.choose_button.invoke()
        wait_for(welcome, lambda: not window.save_button.instate(["disabled"]))
        assert window.session == recording and window.sort_dir == first_sort
        assert window.unit.get() == "5"
        assert choose.call_count == 2
        titles = [call.kwargs["title"].lower() for call in choose.call_args_list]
        assert "open ephys" in titles[0] and "kilosort" in titles[1]

        wait_for(welcome, window.sort_button.winfo_viewable)
        first_image = weakref.ref(window._canvas._tkphoto)
        window.sort_button.invoke()
        wait_for(welcome, lambda: window.unit.get() == "9" and not window.save_button.instate(["disabled"]))
        # Tk images must be released on the UI thread before another loader can collect them.
        assert first_image() is None
        assert tuple(map(int, window.unit_combo.cget("values"))) == (9, 41)
        wait_for(welcome, window.unit_combo.winfo_viewable)
        window.unit_combo.current(1)
        window.unit_combo.event_generate("<<ComboboxSelected>>", when="tail")
        wait_for(welcome, lambda: window._canvas is not None and "Unit 41" in window._canvas.figure.axes[0].get_title())
        axis = window._canvas.figure.axes[0]
        assert recording.name in axis.get_title() and second_sort.name in axis.get_title()
        rates = axis.patches[0].get_data().values
        expected = np.zeros(101)
        expected[[44, 56]] = 2 / .003
        expected[[38, 62]] = 1 / .003
        np.testing.assert_allclose(rates, expected)
        assert welcome.nametowidget(utilities.invoke(command)) is window
        assert (window.session, window.sort_dir, window.unit.get()) == (recording, second_sort, "41")
        last_image = weakref.ref(window._canvas._tkphoto)
        window.destroy()
        assert last_image() is None
        gui.messagebox.showinfo.assert_not_called()
        gui.messagebox.showerror.assert_not_called()
    finally:
        application.quit()


def test_cancelled_or_changed_session_cannot_reuse_another_sessions_sorter(workspace, monkeypatch, tmp_path):
    session, _, _ = workspace
    root = session.host.root
    session.host.active_workspace_document = lambda: None
    first = write_oe_session(tmp_path / "raw data" / "morning")
    second = write_oe_session(tmp_path / "raw data" / "afternoon")
    sort_a = write_sorter(tmp_path / "sort A", [0, 80], [7, 7])
    sort_b = write_sorter(tmp_path / "new sorting" / "sort B", [0, 120], [11, 11])
    chooser = Mock(side_effect=[str(first), str(sort_a), "", str(second), "", str(sort_b)])
    monkeypatch.setattr(acg.filedialog, "askdirectory", chooser)
    window = session.open_tool()
    window.choose_button.invoke()
    wait_for(root, lambda: window._canvas is not None)
    original = window._canvas
    window.choose_button.invoke()
    assert (window.session, window.sort_dir, window._canvas) == (first, sort_a, original)
    window.choose_button.invoke()
    wait_for(root, lambda: chooser.call_count == 5)
    assert window.session == second and window.sort_dir is None
    assert window._canvas is None and window.save_button.instate(["disabled"])
    assert not window.unit_combo.cget("values")
    assert not window.sort_button.instate(["disabled"])
    window.sort_button.invoke()
    wait_for(root, lambda: window._canvas is not None)
    assert (window.session, window.sort_dir, window.unit.get()) == (second, sort_b, "11")
    assert (window.session_path.get(), window.sort_path.get()) == (str(second), str(sort_b))
    assert window._canvas.figure.axes[0].get_title().endswith("Unit 11")


def test_outer_folder_is_rejected_before_the_kilosort_picker(workspace, monkeypatch, tmp_path):
    session, _, _ = workspace
    session.host.active_workspace_document = lambda: None
    outer = tmp_path / "260922_2"
    write_oe_session(outer / "260922")
    chooser = Mock(side_effect=[str(outer)])
    monkeypatch.setattr(acg.filedialog, "askdirectory", chooser)
    window = session.open_tool()
    window.choose_button.invoke()
    wait_for(session.host.root, window.retry_button.winfo_viewable)
    chooser.assert_called_once()
    assert "Open Ephys" in window.notice.cget("text")
    assert window.sort_dir is None and window.sort_button.instate(["disabled"])


def test_closing_standalone_during_validation_never_opens_a_sorter_prompt(workspace, monkeypatch, tmp_path):
    session, _, _ = workspace
    root = session.host.root
    session.host.active_workspace_document = lambda: None
    recording = tmp_path / "raw session"
    choose = Mock(side_effect=[str(recording)])
    monkeypatch.setattr(acg.filedialog, "askdirectory", choose)
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def discover(path):
        assert path == recording
        assert threading.current_thread() is not threading.main_thread()
        started.set()
        assert release.wait(8)
        finished.set()
        return True

    monkeypatch.setattr(acg, "is_openephys_session", discover)
    window = session.open_tool()
    try:
        window.choose_button.invoke()
        wait_for(root, started.is_set)
        window.destroy()
        replacement = session.open_tool()
        assert replacement is not window
        wait_for(root, replacement.winfo_viewable)
    finally:
        release.set()
    wait_for(root, finished.is_set)
    root.update()
    choose.assert_called_once()
    assert replacement.session is None
    assert replacement._canvas is None
    assert replacement.save_button.instate(["disabled"])


@pytest.mark.parametrize("standalone", [True, False], ids=["standalone", "rf_document"])
def test_plain_arrows_follow_unit_order_and_redraw_the_focused_window(workspace, monkeypatch, tmp_path, standalone):
    session, doc, _ = workspace
    root = session.host.root
    raw, sorting = linked_recording(tmp_path, doc)
    if standalone:
        session.host.active_workspace_document = lambda: None
        monkeypatch.setattr(acg.filedialog, "askdirectory", Mock(side_effect=[str(raw), str(sorting)]))
        order = [7, 9, 11]
    else:
        doc.visible_unit_ids = (7, 13, 11, 9)
        order = [7, 11, 9]  # Unit 13 cannot be selected in this RF document.
    window = session.open_tool()
    if standalone:
        window.choose_button.invoke()

    def expect_plot(unit):
        wait_for(root, lambda: window._canvas is not None and
                 window._canvas.figure.axes[0].get_title().endswith(f"Unit {unit}"))
        assert (int(window.unit.get()) if standalone else doc.selected_unit_id) == unit
        assert not window.save_button.instate(["disabled"])

    def focus(widget):
        wait_for(root, widget.winfo_viewable)
        widget.focus_force()
        wait_for(root, lambda: root.focus_get() is widget)

    def press(key):
        target = root.focus_get()
        assert target.winfo_toplevel() is window
        target.event_generate(f"<{key}>", when="tail")
        root.update()

    expect_plot(order[0])
    focus(window._canvas.get_tk_widget())
    press("Right")
    expect_plot(order[1])
    # The new plot replaces the focused Tk canvas. The next arrow must still reach this window.
    press("Left")
    expect_plot(order[0])
    focus(window.unit_combo if standalone else window.save_button)
    press("Left")
    expect_plot(order[-1])
    press("Right")
    expect_plot(order[0])
    modified = ["Shift-Right", "Control-Right", "Alt-Left"]
    if root.tk.call("tk", "windowingsystem") == "aqua":
        modified.append("Command-Right")
    for key in modified:
        press(key)
        assert (int(window.unit.get()) if standalone else doc.selected_unit_id) == order[0]
    assert (window.session, window.sort_dir) == (raw, sorting)
