import hashlib
import io
import json
from dataclasses import replace
from unittest import mock
from zipfile import ZipFile

import pytest

from addon_test_support import release_package
from rfmapping_viewer import addons


def test_install_restart_update_and_uninstall(tmp_path):
    root = tmp_path / "addons"
    store = addons.AddonStore(root)
    assert store.installed() == {}
    item, payload = release_package("ccg")
    store.install(item, payload)
    reopened = addons.AddonStore(root)
    assert reopened.installed() == {"ccg": item}
    original = reopened.module("ccg")
    assert callable(original.open_tool)
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("__init__.py", "def open_tool(application): return 'updated'")
    updated_bytes = output.getvalue()
    updated = replace(item, version="1.0.1", asset="ccg-1.0.1.zip", sha256=hashlib.sha256(updated_bytes).hexdigest())
    with pytest.raises(ValueError, match="SHA-256"):
        reopened.install(updated, payload)
    assert reopened.installed() == {"ccg": item}
    reopened.install(updated, updated_bytes)
    assert reopened.module("ccg").open_tool(None) == "updated"
    assert addons.AddonStore(root).installed() == {"ccg": updated}
    reopened.remove(updated)
    with pytest.raises(ValueError, match="Install"):
        reopened.module("ccg")
    assert list(root.glob("*/*.zip")) == []


def test_latest_catalog_uses_highest_stable_addon_tag():
    item, _ = release_package("roi")
    def release(tag, **overrides):
        return {"tag_name": tag, "draft": False, "prerelease": False, "assets": [{"name": "addons.json"}]} | overrides
    releases = [release("python-v3.0.0"), release("addons-v1.9.0"), release("addons-v1.10.0"),
                release("addons-v2.0.0", prerelease=True), release("addons-v3.0.0", draft=True)]
    with mock.patch.object(addons, "fetch", side_effect=[
        json.dumps(releases), json.dumps({"schema": 1, "addons": [vars(item)]}),
    ]) as fetch:
        assert addons.catalog() == ("addons-v1.10.0", {"roi": item})
    assert fetch.call_args.args[0].endswith("/addons-v1.10.0/addons.json")


def test_untrusted_metadata_cannot_supply_download_or_install_paths():
    item, _ = release_package("ccg")
    for changes in ({"asset": "../ccg.zip"}, {"id": "../ccg"}, {"sha256": "invalid"}):
        with pytest.raises(ValueError):
            addons.Addon.parse(vars(item) | changes)


def test_tampered_installation_is_rejected_before_import(tmp_path):
    item, payload = release_package("roi")
    store = addons.AddonStore(tmp_path)
    store.install(item, payload)
    (tmp_path / item.id / item.asset).write_bytes(b"changed")
    with pytest.raises(ValueError, match="verification"):
        store.module("roi")
