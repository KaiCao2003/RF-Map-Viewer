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
    picker.tree.selection_set(rows)
    picker.tree.event_generate("<<TreeviewSelect>>")
    picker.apply_button.invoke()
    assert not picker.winfo_exists()
