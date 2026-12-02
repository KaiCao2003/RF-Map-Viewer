"""Platform shortcuts call installed add-on actions while preserving text editing."""

import time
from types import SimpleNamespace
from unittest import mock

from addon_test_support import install_test_tools
from gui_test_support import tk_test_root
from rfmapping_viewer.tk_support import ttk


def children(parent):
    for child in parent.winfo_children():
        yield child
        yield from children(child)


def test_generate_shortcut_uses_the_current_form_once(tmp_path):
    root = tk_test_root()
    store = install_test_tools(tmp_path, "companions")
    module = store.module("companions")
    window = module.open_tool(SimpleNamespace(root=root))
    try:
        labels = {w.cget("text"): w for w in children(window) if isinstance(w, ttk.Label)}
        for name, value in (("Kilosort folder", tmp_path), ("Output folder", tmp_path),
                            ("Channels including sync", 384), ("AP gain (µV/count)", 0.195)):
            label = labels[name]
            entry = label.master.grid_slaves(row=label.grid_info()["row"], column=1)[0]
            entry.insert(0, str(value))
        window.update()
        entry.focus_force()
        window.update()
        key = "Command" if window.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        with mock.patch.object(module, "generate", return_value=[tmp_path]) as generate:
            entry.event_generate(f"<{key}-Return>")
            deadline = time.monotonic() + 5
            while not any(str(w.cget("text")).startswith("Saved ") for w in labels.values()):
                window.update()
                assert time.monotonic() < deadline
                time.sleep(.01)
        generate.assert_called_once()
        assert generate.call_args.args == (str(tmp_path), str(tmp_path), "ProbeA")
        assert generate.call_args.kwargs["raw_channels"] == 384
        assert generate.call_args.kwargs["gain"] == 0.195
    finally:
        window.destroy()
