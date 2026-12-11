import hashlib
import io
import json
from dataclasses import asdict
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

import rfmapping_gui as gui
from addon_test_support import release_package
from rfmapping_viewer.addon_api import AddonRuntime
from rfmapping_viewer.addons import AddonStore


def write_catalog(folder, package_id="custom_output", *, version="1.0.0", api=6):
    content = io.BytesIO()
    with ZipFile(content, "w") as package:
        package.writestr("__init__.py", "def open_output(request):\n    return ('received', request)\n")
    name = f"{package_id}-{version}.zip"
    archive = folder / name
    archive.write_bytes(content.getvalue())
    item = dict(id=package_id, version=version, asset=name, sha256=hashlib.sha256(content.getvalue()).hexdigest(),
                name="Alternate Studio", description="", api_version=api, contributes=["output_workspace"])
    catalog = folder / "addons-v3.json"
    catalog.write_text(json.dumps({"schema": 3, "addons": [item]}))
    return catalog, archive


def test_cli_offline_install_dispatch_and_removal(tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "viewer_settings_path", lambda: tmp_path / "profile" / "settings.json")
    catalog, archive = write_catalog(tmp_path)
    profile = AddonStore(tmp_path / "profile" / "addons")
    runtime = AddonRuntime(SimpleNamespace(addons=profile, workspace_documents=tuple), lambda: None, lambda: None)
    assert runtime.output_providers() == ()
    assert gui.main(["--install-addon", str(catalog), "custom_output"]) == 0
    provider, = runtime.output_providers()
    assert provider.source_url == catalog.as_uri()
    request = object()
    assert runtime.open_output(provider, request) == ("received", request)
    profile.set_output_enabled(provider, False)
    assert runtime.output_providers() == ()
    with pytest.raises(ValueError, match="changed"):
        runtime.open_output(provider, request)
    assert gui.main(["--install-addon", str(catalog), "custom_output"]) == 0
    disabled = profile.installed()[provider.id]
    assert not disabled.output_enabled
    profile.set_output_enabled(disabled, True)
    assert runtime.output_providers() == (provider,)
    archive.write_bytes(b"changed")
    assert gui.main(["--install-addon", str(catalog), "custom_output"]) == 1
    assert profile.installed() == {provider.id: provider}
    profile.remove(provider)
    assert runtime.output_providers() == ()
    with pytest.raises(ValueError, match="changed"):
        runtime.open_output(provider, request)


def test_local_provider_requires_current_api_and_canonical_archive(tmp_path):
    catalog, archive = write_catalog(tmp_path, api=5)
    store = AddonStore(tmp_path / "profile")
    with pytest.raises(ValueError, match="newer viewer"):
        store.install_local(catalog, "custom_output")
    contents = json.loads(catalog.read_text())
    contents["addons"][0]["asset"] = "../" + archive.name
    catalog.write_text(json.dumps(contents))
    with pytest.raises(ValueError, match="metadata"):
        store.install_local(catalog, "custom_output")
    assert not store.installed()


def test_advanced_output_upgrades_local_installation_before_signed_exports(tmp_path):
    key = "advanced_output"
    store = AddonStore(tmp_path / "profile")
    runtime = AddonRuntime(SimpleNamespace(addons=store, workspace_documents=tuple), lambda: None, lambda: None)
    catalog, previous = write_catalog(tmp_path, key)
    # Simulate the receipt and ZIP left by a previous viewer in the shared profile.
    folder = store.root / key
    folder.mkdir(parents=True)
    previous.replace(folder / previous.name)
    receipt, = json.loads(catalog.read_text())["addons"]
    receipt.update(name="Advanced Output", source_url=catalog.as_uri())
    (folder / "installed.json").write_text(json.dumps(receipt))
    old = store.installed()[key]
    assert "Update Advanced Output" in old.version_label(old)
    assert runtime.output_providers() == ()

    current, archive = release_package(key)
    catalog.write_text(json.dumps({"schema": 3, "addons": [asdict(current)]}))
    (tmp_path / current.asset).write_bytes(archive)
    updated = store.install_local(catalog, key)
    assert updated.update_available(old)
    assert runtime.output_providers() == (updated,)
    assert callable(store.module(key).open_output)
