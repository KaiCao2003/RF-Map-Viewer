"""Install actual release-format add-ons into an isolated viewer profile."""

import json
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from rfmapping_viewer.addons import Addon, AddonStore

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from release.build_addons import build_package


@lru_cache
def release_package(key):
    source = ROOT / "addons"
    info = json.loads((source / "catalog.json").read_text())[key]
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(scratch)
        item = Addon.parse(build_package(source, key, info, out))
        return item, (out / item.asset).read_bytes()


def install_test_tools(profile, *keys):
    store = AddonStore(profile / "addons")
    for key in keys:
        store.install(*release_package(key))
    return store


def install_output_workspace(viewer):
    from importlib import import_module

    store = viewer._app_root._rfm_application.addons
    store.install(*release_package("advanced_output"))
    return import_module(store.module("advanced_output").__name__ + ".studio")


def install_window_sync(viewer):
    application = viewer._app_root._rfm_application
    if "window_sync" not in application.addons.installed():
        application.addons.install(*release_package("window_sync"))
        application.addons_changed()


def select_sync_partners(viewer, partners):
    install_window_sync(viewer)
    picker = viewer.nametowidget(viewer.addon_toolbar_buttons["window_sync"].invoke())
    selected = {partner.workspace_document for partner in partners}
    rows = [row for row, document in picker.documents.items() if document in selected]
    assert len(rows) == len(partners)
    picker.update()
    modifier = "Command" if picker.tk.call("tk", "windowingsystem") == "aqua" else "Control"
    for row in rows:
        picker.tree.see(row)
        picker.update_idletasks()
        x, y, width, height = picker.tree.bbox(row, "file")
        picker.tree.event_generate(f"<{modifier}-Button-1>", x=x + width // 2, y=y + height // 2)
    picker.update()
    assert set(picker.tree.selection()) == set(rows)
    assert not picker.apply_button.instate(["disabled"])
    picker.apply_button.invoke()
    assert not picker.winfo_exists()
