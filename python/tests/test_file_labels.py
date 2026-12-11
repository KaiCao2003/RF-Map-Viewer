import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

import numpy as np
import pytest

from addon_test_support import install_test_tools, install_window_sync
from gui_test_support import base_payload, tk_test_root
from rfmapping_viewer.addon_api import AddonDocument
from rfmapping_viewer.addon_document import document_snapshot


def test_snapshot_preserves_explicit_ids_and_uses_loaded_companions():
    data = SimpleNamespace(path=Path("session/Probe2/review_shank-0.json"), metadata={},
                           _waveform_store=None, source_identity=None)
    geometry = SimpleNamespace(probe_name="ProbeB", positions_path=None, channels_path=None, channels=[
        SimpleNamespace(shank_id=3), SimpleNamespace(shank_id=1),
    ])
    assert document_snapshot(data, geometry) == AddonDocument(data.path, "Probe2", (0,))
    data.path = Path("session/recordingProbeB/rf.json")
    assert document_snapshot(data, None).probe_name == "ProbeB"
    data.path = Path("session/rf.json")
    assert document_snapshot(data, geometry) == AddonDocument(data.path, "ProbeB", (1, 3))
    assert document_snapshot(data, None) == AddonDocument(data.path, None, ())
    data._waveform_store = SimpleNamespace(manifest={"session": {"probe": "A"}}, manifest_path=None,
                                           channels=[SimpleNamespace(shank_id=0)])
    assert document_snapshot(data, None) == AddonDocument(data.path, "ProbeA", (0,))
    data.metadata = {"probeNumber": 0, "shankIds": [2, 1, 2]}
    assert document_snapshot(data, geometry) == AddonDocument(data.path, "Probe0", (1, 2))
    data.path = Path("session/ProbeA/export_probe2.json")
    data.metadata = {"shankNumber": 0}
    assert document_snapshot(data, geometry) == AddonDocument(data.path, "Probe2", (0,))


def snapshot(path):
    from rfmapping_viewer.rf_model import RFMappingData

    data = RFMappingData(path)
    try:
        return document_snapshot(data, None)
    finally:
        data.close()


def test_legacy_profile_labels_migrate_and_travel_with_file(tmp_path):
    import hashlib
    import shutil

    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    path = tmp_path / "recording_B.json"
    path.write_text(json.dumps(base_payload()), encoding="utf-8")
    before = path.read_bytes()
    host = SimpleNamespace(data_dir=tmp_path / "legacy")
    host.data_dir.mkdir()
    key = hashlib.sha256(os.fsencode(os.path.normcase(path))).hexdigest()
    (host.data_dir / (key + ".json")).write_text('["old"]')
    current = snapshot(path)
    assert module.file_labels(host, current) == ("Probe B", "old")
    assert path.read_bytes() == before
    module.write_labels(current, ("old", "第二次记录"))
    copied = tmp_path / "shared.json"
    shutil.copyfile(path, copied)
    clean = SimpleNamespace(data_dir=tmp_path / "other-profile")
    assert module.custom_labels(clean, snapshot(copied)) == ("old", "第二次记录")
    module.write_labels(snapshot(path), ())
    assert module.custom_labels(host, snapshot(path)) == ()


def test_save_labels_with_open_lazy_indexed_readers(tmp_path):
    from rfmapping_viewer.rf_model import RFMappingData
    from test_indexed_rfmap import write_pair

    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    _, path, _ = write_pair(tmp_path)
    first, peer = RFMappingData(path), RFMappingData(path)
    try:
        assert first.unit_archive.cache_count == peer.unit_archive.cache_count == 1
        module.write_labels(document_snapshot(first, None), ("reviewed",))
        assert snapshot(path).file_labels == ("reviewed",)
        for viewer in (first, peer):
            with pytest.raises(ValueError, match="changed"):
                viewer.unit_archive.by_index(1)
            assert viewer.unit_archive.cache_count == 1
    finally:
        peer.close()
        first.close()


@pytest.mark.parametrize("indexed", [False, True])
@pytest.mark.parametrize("extension", [".json", ".rfmap"])
def test_save_preserves_scientific_data_and_unknown_fields(tmp_path, indexed, extension):
    from test_indexed_rfmap import write_pair

    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    text, archive, _ = write_pair(tmp_path)
    path = tmp_path / ("labeled" + extension)
    (archive if indexed else text).rename(path)
    if indexed:
        with ZipFile(path, "a") as writer:
            writer.comment = b"third party"
            writer.writestr("extra.bin", b"unknown\0payload")
        with ZipFile(path) as reader:
            payload = {member: reader.read(member) for member in reader.namelist() if member != "metadata.npy"}
            raw = np.load(io.BytesIO(reader.read("metadata.npy")), allow_pickle=False).tobytes()
    else:
        raw = path.read_bytes()
        raw = raw.replace(b"{", b'{\n"future":1.234567890123456789e+10,', 1) + b'\n'
        path.write_bytes(raw)
    for labels in (("review",), ("review", "second"), ()):
        module.write_labels(snapshot(path), labels)
        assert snapshot(path).file_labels == labels
    if indexed:
        with ZipFile(path) as reader:
            assert reader.comment == b"third party"
            assert len(reader.namelist()) == len(payload) + 1
            assert {name: reader.read(name) for name in payload} == payload
            updated = np.load(io.BytesIO(reader.read("metadata.npy")), allow_pickle=False).tobytes()
    else:
        updated = path.read_bytes()
    assert updated == raw.replace(b"{", b'{"rfmapFileLabels":[],', 1)


@pytest.mark.parametrize("current", ['"invalid"', '["same"],"rfmapFileLabels":["same"]'])
def test_ambiguous_embedded_labels_leave_source_intact(tmp_path, current):
    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    path = tmp_path / "recording.json"
    path.write_text(json.dumps(base_payload()).replace("{", '{"rfmapFileLabels":' + current + ",", 1))
    original = path.read_bytes()
    with pytest.raises(ValueError):
        module.write_labels(snapshot(path), ("new",))
    assert path.read_bytes() == original


def test_concurrent_writers_and_read_only_source(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    path = tmp_path / "data.json"
    path.write_text(json.dumps(base_payload()))
    document = snapshot(path)
    ready = Barrier(2)

    def write(label):
        ready.wait(timeout=5)
        try:
            module.write_labels(document, (label,))
        except ValueError as error:
            assert "changed" in str(error)
            return None
        return label

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(write, ["first", "second"]))
    assert results.count(None) == 1
    assert snapshot(path).file_labels == tuple(item for item in results if item)
    original = path.read_bytes()
    path.chmod(0o444)
    try:
        with pytest.raises(PermissionError):
            module.write_labels(snapshot(path), ("denied",))
    finally:
        path.chmod(0o644)
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".rf-labels-*"))


def test_failed_replace_preserves_file(tmp_path, monkeypatch):
    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    path = tmp_path / "recording.json"
    path.write_text(json.dumps(base_payload()))
    current = snapshot(path)
    original = path.read_bytes()
    monkeypatch.setattr(os, "replace", Mock(side_effect=PermissionError("RF file busy")))
    with pytest.raises(PermissionError):
        module.write_labels(current, ("new",))
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".rf-labels-*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows source handles deny replacement")
def test_windows_concurrent_save_keeps_source_available_for_replace(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import sys
    from threading import Event

    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    path = tmp_path / "recording.json"
    path.write_text(json.dumps(base_payload()))
    document = snapshot(path)
    storage = sys.modules[module.write_labels.__module__]
    copy_json = storage._write_json
    copying, resume = Event(), Event()

    def pause_first(source, output, document, labels):
        if labels == ("first",):
            copying.set()
            assert resume.wait(timeout=10)
        return copy_json(source, output, document, labels)

    monkeypatch.setattr(storage, "_write_json", pause_first)
    with ThreadPoolExecutor(1) as worker:
        first = worker.submit(module.write_labels, document, ("first",))
        try:
            assert copying.wait(timeout=10)
            with pytest.raises(ValueError, match="Another save is in progress"):
                module.write_labels(document, ("second",))
        finally:
            resume.set()
        first.result()
    assert snapshot(path).file_labels == ("first",)
    assert not path.with_name(".recording.json.labels.lock").exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX ctime detects in-place edits with restored mtime")
def test_in_place_change_with_restored_mtime_prevents_replace(tmp_path, monkeypatch):
    import sys

    module = install_test_tools(tmp_path, "file_labels").module("file_labels")
    storage = sys.modules[module.write_labels.__module__]
    path = tmp_path / "recording.json"
    original = json.dumps(base_payload()).encode()
    updated = original.replace(b'"unitPool": [42]', b'"unitPool": [43]')
    assert updated != original and len(updated) == len(original)
    path.write_bytes(original)
    document = snapshot(path)
    copy_json = storage._write_json

    def external_edit(*args):
        copy_json(*args)
        before = path.stat()
        path.write_bytes(updated)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

    monkeypatch.setattr(storage, "_write_json", external_edit)
    with pytest.raises(ValueError, match="changed"):
        module.write_labels(document, ("review",))
    assert path.read_bytes() == updated
    assert not list(tmp_path.glob(".rf-labels-*"))


def wait_for_ui(root, condition):
    import time

    deadline = time.monotonic() + 10
    while not condition() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.005)
    assert condition()


def test_open_viewers_refresh_on_install_edit_and_uninstall(tmp_path):
    import rfmapping_gui as gui

    tk_test_root()
    profile = tmp_path / "profile"
    path = tmp_path / "recording_B.json"
    original = json.dumps(base_payload())
    path.write_text(original, encoding="utf-8")
    with patch.object(gui, "viewer_settings_path", return_value=profile / "settings.json"):
        viewer = gui.RFMViewer(gui.RFMappingData(path))
    root = viewer._app_root
    try:
        other = gui.RFMViewer(gui.RFMappingData(path), master=root)
        app = root._rfm_application
        assert not viewer.file_labels_label.winfo_manager()
        install_test_tools(profile, "file_labels")
        app.addons_changed()
        assert viewer.file_labels_label.cget("text") == "Probe B"
        editor = app.open_addon("file_labels")
        editor.editor.insert("end", "Review\nReplicate")
        root.update()
        editor.editor.focus_force()
        root.update()
        modifier = "Command" if editor.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        editor.editor.event_generate(f"<{modifier}-a>")
        assert editor.editor.get("sel.first", "sel.last") == "Review\nReplicate"
        assert editor.field.cget("style") == editor.styles.input_frame
        assert editor.field.instate(["focus"])
        assert editor.save_button.cget("style") == editor.styles.action
        assert editor.cancel_button.cget("style") == editor.styles.button
        with patch.object(gui.messagebox, "askokcancel", return_value=False) as warning:
            editor.save_button.invoke()
        assert path.name in warning.call_args.args[1]
        detail = warning.call_args.kwargs["detail"]
        assert "Older viewers" in detail
        assert "Uninstalling File Labels" in detail and "rerun the original analysis" in detail
        assert editor.winfo_exists() and path.read_text() == original
        with patch.object(gui.messagebox, "askokcancel", return_value=True):
            editor.save_button.invoke()
        wait_for_ui(root, lambda: all(w.file_labels == ("Probe B", "Review", "Replicate") and not w._reload_active
                                     for w in (viewer, other)))
        for window in (viewer, other):
            assert window.file_labels_label.cget("text") == "Probe B  ·  Review  ·  Replicate"
            assert window.file_labels_label.winfo_manager() == "grid"
            window.data.source_identity.verify_path()
        install_window_sync(viewer)
        picker = viewer.nametowidget(viewer.addon_toolbar_buttons["window_sync"].invoke())
        row = picker.tree.get_children()[0]
        assert picker.tree.set(row, "labels") == "Probe B · Review · Replicate"
        picker.destroy()
        viewer.workspace._populate_menu(show_documents=True)
        assert "Review · Replicate" in viewer.workspace.tab_menu.entrycget("end", "label")
        app.addons.remove(app.addons.installed()["file_labels"])
        app.addons_changed()
        assert not other.file_labels_label.winfo_manager()
        assert json.loads(path.read_text()) == base_payload() | {"rfmapFileLabels": ["Review", "Replicate"]}
    finally:
        root._rfm_quitting = True
        root.destroy()


def test_cli_file_labels_edits_requested_rf_document(tmp_path, monkeypatch):
    import rfmapping_gui as gui

    tk_test_root()
    profile = tmp_path / "profile"
    install_test_tools(profile, "file_labels")
    path = tmp_path / "rf_A.json"
    path.write_text(json.dumps(base_payload()), encoding="utf-8")
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: profile / "settings.json")

    def edit(viewer, window):
        assert window.document.path == path
        window.editor.insert("end", "CLI")
        with patch.object(gui.messagebox, "askokcancel", return_value=True):
            window.save_button.invoke()
        wait_for_ui(viewer._app_root, lambda: not window.winfo_exists())

    monkeypatch.setattr(gui.RFMViewer, "wait_window", edit)
    assert gui.main(["--utility", "file_labels", "--rf", str(path)]) == 0
    assert snapshot(path).file_labels == ("CLI",)
