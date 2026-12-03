import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from addons.acg import activate_workspace, window as acg
from gui_test_support import tk_test_root
from rfmapping_viewer.tk_support import TK_AVAILABLE, tk


class Document:
    def __init__(self):
        self.path = Path("/recordings/m20/260922/260922_1/data/ProbeB/unit.rfmap")
        self.selected_unit_id = 7
        self.visible = {7, 9, 11}

    def can_select_unit(self, unit):
        return unit in self.visible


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
    host = SimpleNamespace(root=root, active_workspace_document=lambda: doc, active_document=lambda: snapshot)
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


def test_synced_selection_discards_outdated_work_and_exports_current_unit(workspace, monkeypatch, tmp_path):
    from PIL import Image
    import pandas as pd

    session, doc, _ = workspace
    root = session.host.root
    release = threading.Event()
    calls = []

    def compute(session_dir, probe, unit, bin_size, window_size):
        calls.append((session_dir.name, probe, unit, bin_size, window_size))
        assert threading.current_thread() is not threading.main_thread()
        if unit == 7:
            assert release.wait(8)
        return pd.Series([1., 0., 1.], index=[-0.001, 0., 0.001], name=unit)

    monkeypatch.setattr(acg, "compute_autocorrelogram", compute)
    window = session.open_tool()
    try:
        wait_for(root, lambda: len(calls) == 1)
        for unit in (9, 11):
            # The sync add-on applies the selection to our document after this event.
            session.event("changed", object())
            doc.selected_unit_id = unit
            root.update_idletasks()
        assert window.save_button.instate(["disabled"])
        assert "Unit 11" in window.heading.cget("text")
    finally:
        release.set()
    wait_for(root, lambda: not window.save_button.instate(["disabled"]))
    assert calls == [("260922_1", "B", unit, .001, .05) for unit in (7, 11)]
    canvas = window._canvas
    assert session.open_tool() is window
    assert window._canvas is canvas
    assert not window.probe_combo.winfo_manager()
    assert not window.choose_button.winfo_manager()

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
        session.event("units_changed", None)
        return str(stale_output)

    monkeypatch.setattr(acg.filedialog, "asksaveasfilename", invalidate_during_dialog)
    window.save_button.invoke()
    root.update_idletasks()
    assert not stale_output.exists()
    assert window._canvas is None
    assert window.save_button.instate(["disabled"])
    assert "available" in window.notice.cget("text")
    session.event("closed", doc)
    assert not window.winfo_exists()
    assert not session.windows


def test_choose_source_for_detached_map_and_close_during_load(workspace, monkeypatch, tmp_path):
    session, doc, snapshot = workspace
    doc.path = tmp_path / "copy.rfmap"
    snapshot.probe_name = None
    doc.metadata_value = lambda _key: None
    compute = Mock(side_effect=FileNotFoundError("Missing spike file"))
    monkeypatch.setattr(acg, "compute_autocorrelogram", compute)
    window = session.open_tool()
    root = session.host.root
    assert window.choose_button.winfo_manager()
    assert window.probe_combo.winfo_manager()
    assert window.save_button.instate(["disabled"])
    choose = tmp_path / "260922_2"
    monkeypatch.setattr(acg.filedialog, "askdirectory", lambda **kwargs: str(choose))
    window.choose_button.invoke()
    assert window.session == choose
    assert "probe" in window.notice.cget("text")
    assert not compute.called
    wait_for(root, window.probe_combo.winfo_viewable)
    window.probe_combo.current(0)
    window.probe_combo.event_generate("<<ComboboxSelected>>", when="tail")
    wait_for(root, lambda: "Missing spike file" in window.notice.cget("text"))
    compute.assert_called_once_with(choose, "A", 7, .001, .05)
    assert window.save_button.instate(["disabled"])
    release = threading.Event()
    monkeypatch.setattr(acg, "compute_autocorrelogram", lambda *_: release.wait(8))
    try:
        window.refresh(force=True)
        pending = window._poll_after
        session.event("closed", doc)
        assert pending not in root.tk.call("after", "info")
        root.update()
    finally:
        release.set()
