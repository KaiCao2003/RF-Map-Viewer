import hashlib
import io
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.error import HTTPError
from zipfile import ZipFile

import pytest

from addon_test_support import release_package
from rfmapping_viewer import addons


def wait_for_job(window, *, installed=None):
    deadline = time.monotonic() + 4
    def done():
        return not window.busy and (installed is None or installed in window.installed)
    while not done() and time.monotonic() < deadline:
        window.update()
        time.sleep(.01)
    assert done()


def test_install_restart_update_and_uninstall(tmp_path):
    root = tmp_path / "addons"
    store = addons.AddonStore(root)
    assert store.installed() == {}
    item, payload = release_package("ccg")
    store.install(item, payload)
    first_module = store.module("ccg")
    reopened = addons.AddonStore(root)
    assert reopened.installed() == {"ccg": item}
    original = reopened.module("ccg")
    assert first_module.analysis.__package__ == first_module.__name__
    assert original.analysis.__package__ == original.__name__
    assert callable(original.open_tool)
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("__init__.py", "def open_tool(application): return 'updated'")
    updated_bytes = output.getvalue()
    updated = replace(item, version="2.0.0", asset="ccg-2.0.0.zip", sha256=hashlib.sha256(updated_bytes).hexdigest())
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
    tags = ["python-v3.0.0", "addons-v1.9.0", "addons-v1.10.0", "addons-v2.0.0-beta"]
    tag = "addons-v1.10.0"
    release = {"tag_name": tag, "draft": False, "prerelease": False,
               "assets": [{"name": name, "state": "uploaded"} for name in ("addons.json", item.asset)]}
    replies = {
        f"{addons.API}/git/matching-refs/tags/addons-v": [{"ref": "refs/tags/" + value} for value in tags],
        f"{addons.API}/releases/tags/{tag}": release,
        f"{addons.DOWNLOAD}/{tag}/addons.json": {"schema": 1, "addons": [vars(item)]},
    }
    with mock.patch.object(addons, "fetch", side_effect=lambda url: json.dumps(replies[url])):
        assert addons.catalog() == ("addons-v1.10.0", {"roi": item})


@pytest.mark.parametrize("unavailable", ["tag only", "draft", "prerelease", "catalog missing",
                                         "catalog uploading", "full index uploading", "v3 index uploading", "catalog 404", "utility missing"])
def test_catalog_keeps_previous_release_until_new_tag_is_published(unavailable):
    item, _ = release_package("roi")
    newest, previous = "addons-v2.0.0", "addons-v1.0.0"
    refs = [{"ref": f"refs/tags/{tag}"} for tag in (previous, newest)]
    catalog_payload = {"schema": 1, "addons": [vars(item)]}
    assets = [{"name": name, "state": "uploaded"} for name in ("addons.json", item.asset)]

    def fetch(url):
        if url.endswith("matching-refs/tags/addons-v"):
            return json.dumps(refs)
        if url.endswith("/addons.json"):
            if newest in url and unavailable == "catalog 404":
                raise HTTPError(url, 404, "Not Found", {}, None)
            return json.dumps(catalog_payload)
        tag = url.split("/releases/tags/")[1]
        release = {"tag_name": tag, "draft": False, "prerelease": False, "assets": assets}
        if tag == newest:
            if unavailable == "tag only":
                raise HTTPError(url, 404, "Not Found", {}, None)
            if unavailable in {"draft", "prerelease"}:
                release[unavailable] = True
            if unavailable == "catalog missing":
                release["assets"] = assets[1:]
            if unavailable == "catalog uploading":
                release["assets"] = [{"name": "addons.json", "state": "starter"}, assets[1]]
            if unavailable == "full index uploading":
                release["assets"] = assets + [{"name": "addons-v2.json", "state": "starter"}]
            if unavailable == "v3 index uploading":
                release["assets"] = assets + [{"name": "addons-v3.json", "state": "starter"}]
            if unavailable == "utility missing":
                release["assets"] = assets[:1]
        return json.dumps(release)

    with mock.patch.object(addons, "fetch", side_effect=fetch):
        assert addons.catalog() == (previous, {"roi": item})


def test_catalog_reports_network_errors():
    refs = [{"ref": "refs/tags/addons-v1.0.0"}]
    error = HTTPError(addons.API, 403, "Rate Limited", {}, None)
    with mock.patch.object(addons, "fetch", side_effect=[json.dumps(refs), error]):
        with pytest.raises(HTTPError) as raised:
            addons.catalog()
    assert raised.value is error


def test_legacy_receipts_and_new_catalog_presentation():
    item, _ = release_package("roi")
    legacy = vars(item).copy()
    legacy.pop("symbol")
    legacy.pop("tint")
    legacy.pop("api_version")
    legacy.pop("contributes")
    assert addons.Addon.parse(legacy).symbol == "puzzlepiece.extension"
    assert addons.Addon.parse(legacy).api_version == 0
    assert addons.Addon.parse(legacy).compatible
    assert item.symbol == "scope"
    assert item.tint == "purple"
    older = replace(item, version="1.0.0")
    assert item.update_available(older)
    assert older.version in item.version_label(older)
    assert item.version in item.version_label(older)


def test_untrusted_metadata_cannot_supply_download_or_install_paths():
    item, _ = release_package("ccg")
    for changes in ({"asset": "../ccg.zip"}, {"id": "../ccg"}, {"sha256": "invalid"}):
        with pytest.raises(ValueError):
            addons.Addon.parse(vars(item) | changes)


def test_published_index_discovers_extensions_and_preserves_legacy_packages(tmp_path):
    from addon_test_support import ROOT
    from release.build_addons import build_addons

    build_addons(ROOT / "addons", tmp_path)
    legacy = json.loads((tmp_path / "addons.json").read_bytes())
    legacy_items = {entry["id"]: addons.Addon.parse(entry) for entry in legacy["addons"]}
    assert set(legacy_items) == {"ccg", "companions", "roi"}
    assert all(item.api_version == 0 for item in legacy_items.values())
    tag = "addons-v1.0.5"
    assets = [{"name": path.name, "state": "uploaded"} for path in tmp_path.iterdir()]
    replies = {
        f"{addons.API}/git/matching-refs/tags/addons-v": json.dumps([{"ref": "refs/tags/" + tag}]),
        f"{addons.API}/releases/tags/{tag}": json.dumps({
            "tag_name": tag, "draft": False, "prerelease": False, "assets": assets}),
        f"{addons.DOWNLOAD}/{tag}/addons-api7.json": (tmp_path / "addons-api7.json").read_bytes(),
    }
    with mock.patch.object(addons, "fetch", side_effect=replies.__getitem__):
        release_tag, items = addons.catalog()
    assert release_tag == tag
    assert items["acg"].api_version == 7
    assert items["acg"].contributes == ("command", "workspace")
    assert items["file_labels"].contributes == ("command", "file_labels")
    assert items["window_sync"].contributes == ("command", "workspace")
    assert items["window_sync"].compatible
    assert items["file_labels"].compatible
    assert all(items[key].sha256 == item.sha256 for key, item in legacy_items.items())


def test_release_preserves_prior_window_sync_archives_for_each_desktop_api(tmp_path):
    from addon_test_support import ROOT
    from release.build_addons import build_addons

    previous = tmp_path / "previous"
    previous.mkdir()
    data = b"previously published package"
    entry = vars(release_package("window_sync")[0]) | {
        "version": "1.0.0", "asset": "window_sync-1.0.0.zip", "api_version": 3,
        "sha256": hashlib.sha256(data).hexdigest(), "contributes": ["command", "workspace"],
    }
    (previous / "addons-v2.json").write_text(json.dumps({"schema": 2, "addons": [entry]}))
    (previous / entry["asset"]).write_bytes(data)
    grouped = entry | {"version": "1.1.0", "asset": "window_sync-1.1.0.zip", "api_version": 4,
                       "sha256": hashlib.sha256(b"grouped sync").hexdigest()}
    (previous / "addons-v3.json").write_text(json.dumps({"schema": 3, "addons": [grouped]}))
    (previous / grouped["asset"]).write_bytes(b"grouped sync")
    output = tmp_path / "catalog"
    build_addons(ROOT / "addons", output, previous)
    v2 = {item["id"]: item for item in json.loads((output / "addons-v2.json").read_bytes())["addons"]}
    v3 = {item["id"]: item for item in json.loads((output / "addons-v3.json").read_bytes())["addons"]}
    assert v2["window_sync"]["sha256"] == entry["sha256"]
    assert (output / v2["window_sync"]["asset"]).read_bytes() == data
    latest = {item["id"]: item for item in json.loads((output / "addons-api7.json").read_bytes())["addons"]}
    assert v3["window_sync"] == grouped
    assert (output / grouped["asset"]).read_bytes() == b"grouped sync"
    assert latest["window_sync"]["api_version"] == latest["advanced_output"]["api_version"] == 7
    assert max(item["api_version"] for item in v2.values()) <= 3
    assert max(item["api_version"] for item in v3.values()) <= 6
    (previous / entry["asset"]).write_bytes(b"incomplete download")
    with pytest.raises(ValueError, match="digest mismatch"):
        build_addons(ROOT / "addons", output, previous)


@pytest.mark.parametrize("override", [{"api_version": addons.ADDON_API_VERSION + 1}, {"contributes": ["future_hook"]}])
def test_future_addon_is_visible_but_cannot_be_installed(tmp_path, override):
    base, content = release_package("ccg")
    item = addons.Addon.parse(vars(base) | override)
    assert not item.compatible
    assert "requires a newer viewer" in item.version_label(None)
    with pytest.raises(ValueError, match="newer viewer"):
        addons.AddonStore(tmp_path).install(item, content)
    assert not list(tmp_path.iterdir())


def test_contributions_are_dispatched_by_capability_and_isolate_provider_errors(tmp_path, caplog):
    from rfmapping_viewer.addon_api import AddonDocument, AddonRuntime

    application = mock.Mock()
    application.addons = store = addons.AddonStore(tmp_path / "addons")
    document = AddonDocument(tmp_path / "rf.json", "ProbeA", (0, 2))
    refresh = mock.Mock()
    runtime = AddonRuntime(application, lambda: document, refresh)

    def install(key, hooks, code):
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("__init__.py", code)
        data = buffer.getvalue()
        item = addons.Addon(key, key.title(), "", "1.0.0", key + "-1.0.0.zip",
                           hashlib.sha256(data).hexdigest(), api_version=1, contributes=hooks)
        store.install(item, data)
        return item

    install("bad", ("file_labels",), "def file_labels(host, doc): return 'bad result'")
    install("tool", ("command",), "def open_tool(host): return host.active_document()")
    item = install("arbitrary", ("file_labels",), """
def file_labels(host, doc):
    assert host.data_dir.name == "arbitrary" and host.data_dir.is_dir()
    return [doc.probe_name, str(doc.shank_ids[-1]), doc.probe_name]
""")
    assert runtime.open_command("tool") == document
    with pytest.raises(ValueError, match="no menu command"):
        runtime.open_command("arbitrary")
    assert runtime.file_labels(document) == ("ProbeA", "2")
    assert "Cannot display file labels from bad" in caplog.text
    store.remove(item)
    runtime.refresh_providers()
    assert runtime.file_labels(document) == ()


def test_workspace_session_handles_commands_and_is_replaced_on_update(tmp_path):
    from rfmapping_viewer.addon_api import AddonRuntime

    app = mock.Mock()
    store = app.addons
    store.root = tmp_path / "addons"
    receipts = {}
    store.installed.side_effect = receipts.copy
    first, second = mock.Mock(), mock.Mock()
    store.load_module.return_value.activate_workspace.side_effect = (first, second)
    first.toolbar_action.return_value = ("Link…", True, "")
    first.navigation_units.return_value = (3, 7)
    runtime = AddonRuntime(app, mock.Mock(), mock.Mock())
    doc = mock.Mock()

    assert runtime.toolbar_actions(doc) == []
    base, _ = release_package("window_sync")
    receipts["example"] = replace(base, id="example", api_version=4)
    runtime.refresh_providers()
    runtime.refresh_providers()
    first.event.assert_called_once_with("groups_changed", None, None)
    first.event.reset_mock()
    assert runtime.open_command("example") is first.open_tool.return_value
    runtime.event("settings", doc, "new settings")
    first.event.assert_called_once_with("settings", doc, "new settings")
    assert runtime.navigation_units(doc) == (3, 7)
    assert runtime.toolbar_actions(doc) == [("example", "Link…", True, "")]

    receipts["example"] = replace(receipts["example"], version="2.0.0")
    assert runtime.open_command("example") is second.open_tool.return_value
    first.close.assert_called_once_with()
    receipts.clear()
    runtime.refresh_providers()
    second.close.assert_called_once_with()
    assert runtime.navigation_units(doc) is None
    assert not runtime.toolbar_actions(doc)


def test_tampered_installation_is_rejected_before_import(tmp_path):
    item, payload = release_package("roi")
    store = addons.AddonStore(tmp_path)
    store.install(item, payload)
    (tmp_path / item.id / item.asset).write_bytes(b"changed")
    with pytest.raises(ValueError, match="verification"):
        store.module("roi")


def test_manager_lists_available_tools_and_only_adds_an_installed_command(tmp_path):
    import rfmapping_gui as gui
    from gui_test_support import tk_test_root

    tk_test_root()
    item, payload = release_package("ccg")
    with mock.patch.object(gui, "viewer_settings_path", return_value=tmp_path / "settings.json"):
        viewer = gui.RFMViewer()
    application = viewer._app_root._rfm_application
    parent = viewer._menu
    if gui.sys.platform == "darwin":
        parent = parent.nametowidget(parent.entrycget("RF Map Viewer", "menu"))
    menu = parent.nametowidget(parent.entrycget("Utilities", "menu"))

    def labels():
        menu.tk.call(menu.cget("postcommand"))
        return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
                if menu.type(i) == "command"]

    try:
        assert labels() == ["Add-ons…"]
        with mock.patch.object(addons, "desktop_catalog", return_value=("addons-v1.0.0", {item.id: item})):
            menu.invoke("Add-ons…")
            window = application.addons_window
            wait_for_job(window)
        if window.native_view is not None:
            install = lambda: window.native_view.buttons[(item.id, "get")].performClick_(None)
            remove = lambda: window._remove(item.id)
        else:
            assert window.list.item(item.id, "values") == (f"Available {item.version}",)
            install = window.install.invoke
            remove = window.remove.invoke
        with mock.patch.object(addons, "fetch", return_value=payload):
            install()
            wait_for_job(window, installed=item.id)
        assert "Cross-correlogram…" in labels()
        tool_window = gui.tk.Toplevel(application.root)
        with mock.patch.object(application, "open_crosscorrelogram", return_value=tool_window) as open_tool:
            menu.invoke("Cross-correlogram…")
            open_tool.assert_called_once()
        remove()
        assert labels() == ["Add-ons…"]
        assert window.status.get() == "Cross-correlogram removed. Its open windows still work until you close them."
        assert tool_window.winfo_exists()
        tool_window.destroy()
        assert item.id not in window.open_addon_ids
    finally:
        application.quit()


@pytest.mark.parametrize("updating", [False, True])
def test_file_labels_warns_before_download(tmp_path, updating):
    from gui_test_support import tk_test_root
    from rfmapping_viewer import addons_window

    item, payload = release_package("file_labels")
    store = addons.AddonStore(tmp_path)
    if updating:
        previous = replace(item, version="1.1.0", asset="file_labels-1.1.0.zip")
        store.install(previous, payload)
    before = store.installed()
    with mock.patch.object(addons, "desktop_catalog", return_value=("addons-test", {item.id: item})):
        window = addons_window.AddonsWindow(tk_test_root(), store)
        try:
            wait_for_job(window)
            with (mock.patch.object(addons_window.messagebox, "askokcancel", side_effect=[False, True]) as warn,
                  mock.patch.object(addons, "fetch", return_value=payload) as fetch):
                window._install(item.id)
                assert warn.call_args.args[1] == ("Update File Labels?" if updating else "Install File Labels?")
                assert warn.call_args.kwargs["default"] == "cancel"
                detail = warn.call_args.kwargs["detail"]
                assert "Uninstalling File Labels" in detail and "rerun the original analysis" in detail
                fetch.assert_not_called()
                assert not window.busy and not window.installing and store.installed() == before
                window._install(item.id)
                wait_for_job(window)
                fetch.assert_called_once_with(f"{addons.DOWNLOAD}/addons-test/{item.asset}")
                assert store.installed()[item.id] == item
        finally:
            window.destroy()


def test_standalone_utility_exits_and_does_not_load_rf_without_request(tmp_path):
    import rfmapping_gui as gui

    rf = tmp_path / "context.rfmap"
    rf.write_bytes(b"unused context")
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("__init__.py", """
import tkinter as tk
def open_tool(application):
    assert application.utility_source.name == "context.rfmap"
    window = tk.Toplevel(application.root)
    window.after(50, window.destroy)
    return window
""")
    blob = buffer.getvalue()
    item = addons.Addon("custom", "Custom", "Test", "1.0.0", "custom-1.0.0.zip", hashlib.sha256(blob).hexdigest())
    addons.AddonStore(tmp_path / "addons").install(item, blob)
    with (mock.patch.object(gui, "viewer_settings_path", return_value=tmp_path / "settings.json"),
          mock.patch.object(gui, "RFMappingData", side_effect=AssertionError("read RF data"))):
        assert gui.main(["--utility", "custom", "--rf", str(rf)]) == 0
        assert gui.main(["--utility", "missing"]) == 2


def test_native_view_uses_shared_jobs_and_detaches_before_closing(tmp_path):
    from gui_test_support import tk_test_root
    from rfmapping_viewer import addons_window

    root = tk_test_root()
    item, payload = release_package("ccg")
    catalog = {item.id: item}
    view_class = mock.Mock()
    view = view_class.return_value
    with (mock.patch.object(addons_window, "_native_view_class", return_value=view_class),
          mock.patch.object(addons, "desktop_catalog", return_value=("addons-v1.0.0", catalog)) as fetch_catalog):
        changed = mock.Mock()
        window = addons_window.AddonsWindow(root, addons.AddonStore(tmp_path), on_change=changed)
        owner, refresh, install, remove = view_class.call_args.args
        assert owner is window
        try:
            view.update.assert_called_with({}, {}, True, "Checking official catalog…", installing=False)
            wait_for_job(window)
            view.update.assert_called_with(catalog, {}, False, "1 add-on · 0 installed", installing=False)
            changed.assert_not_called()
            with mock.patch.object(addons, "fetch", return_value=payload) as fetch:
                install(item.id)
                view.update.assert_called_with(catalog, {}, True, f"Downloading {item.name}…", installing=True)
                with mock.patch.object(addons_window.messagebox, "showinfo"):
                    window.request_close()
                assert window.winfo_exists()
                refresh()
                wait_for_job(window)
                fetch.assert_called_once_with(f"{addons.DOWNLOAD}/addons-v1.0.0/{item.asset}")
                fetch_catalog.assert_called_once()
            view.update.assert_called_with(catalog, catalog, False, f"{item.name} {item.version} installed.", installing=False)
            changed.assert_called_once_with()
            fetch_catalog.side_effect = OSError("Catalog offline")
            refresh()
            wait_for_job(window)
            view.update.assert_called_with(catalog, catalog, False, "Catalog offline", installing=False)
            remove(item.id)
            view.update.assert_called_with(catalog, {}, False, f"{item.name} removed.", installing=False)
            assert changed.call_count == 2
            refresh()
            callback = window._poll_id
            window.request_close()
            assert callback not in root.tk.call("after", "info")
            view.detach.assert_called_once_with()
        finally:
            if window.winfo_exists():
                window.destroy()

def test_shortcut_collisions_and_native_reservations_leave_commands_available(tmp_path):
    from rfmapping_viewer.addon_api import AddonRuntime

    base, _ = release_package("fast_switch")
    app = mock.Mock()
    app.workspace_documents.return_value = ()
    app.addons.root = tmp_path / "addons"
    receipts = {key: replace(base, id=key, shortcut=shortcut)
                for key, shortcut in (("first", "Primary+J"), ("second", "Primary+J"), ("native", "Primary+W"))}
    app.addons.installed.side_effect = receipts.copy
    runtime = AddonRuntime(app, mock.Mock(), mock.Mock())
    runtime.refresh_providers()
    assert runtime.shortcuts == {}
    assert runtime.open_command("first") is not None

    del receipts["first"]
    runtime.refresh_providers()
    assert runtime.shortcuts == {"j": "second"}
    app.addons.installed.reset_mock()
    runtime.open_command("second", workspace_action=True)
    app.addons.installed.assert_not_called()


def test_earlier_window_sync_receipt_can_be_updated():
    current, _ = release_package("window_sync")
    previous = replace(current, version="1.0.0", api_version=3)
    assert not previous.compatible and "Update Window Sync" in previous.version_label(previous)
    assert current.compatible and current.update_available(previous)
    assert replace(previous, id="another_workspace").compatible


def test_subscribed_source_through_viewer_install_update_and_removal(tmp_path):
    import rfmapping_gui as gui
    from gui_test_support import tk_test_root
    from rfmapping_viewer import addons_window

    site = tmp_path / "site"
    packages = site / "packages"
    packages.mkdir(parents=True)
    requests = []

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=site, **kwargs)

        def log_message(self, *args):
            requests.append(self.path)

    def package(version):
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("__init__.py", "def open_tool(host):\n"
                             f"    (host.data_dir / 'invoked').write_text('{version}')\n")
        return buffer.getvalue()

    archive_path = packages / "prettier.addon"
    archive_path.write_bytes(package("1.0.1"))
    entry = dict(id="prettier", name="Prettier", description="Format JSON.",
                 install_message="Formatting rewrites the file. Back it up first.",
                 download_url="prettier.addon", version="1.0.1", sha256=hashlib.sha256(archive_path.read_bytes()).hexdigest(),
                 api_version=1, contributes=["command"])
    index = site / "catalog.json"
    def publish():
        index.write_text(json.dumps({"schema": 3, "download_base_url": "packages", "addons": [entry]}))
    publish()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/catalog.json"
    profile = tmp_path / "profile"
    tk_test_root()
    with mock.patch.object(gui, "viewer_settings_path", return_value=profile / "settings.json"):
        viewer = gui.RFMViewer()
    app = viewer._app_root._rfm_application
    try:
        with mock.patch.object(addons, "desktop_catalog", side_effect=OSError("Official catalog offline")):
            app.manage_addons()
            window = app.addons_window
            wait_for_job(window)
        with mock.patch("tkinter.simpledialog.askstring", return_value=url):
            if window.native_view is None:
                window._build_sources_menu()
                window.sources_menu.invoke("Add Source…")
            else:
                window.add_source()
            wait_for_job(window)
        item = window.catalog["prettier"]
        assert item.download_url == url.replace("catalog.json", "packages/prettier.addon")
        assert item.source_url == url and window.sources == (url,)
        assert addons.AddonStore(app.addons.root).sources() == (url,)
        with mock.patch.object(addons_window.messagebox, "askokcancel", side_effect=[False, True]) as prompt:
            window._install(item.id)
            assert prompt.call_args.kwargs["detail"] == entry["install_message"]
            assert requests == ["/catalog.json"] and not app.addons.installed()
            window._install(item.id)
            wait_for_job(window, installed=item.id)
        assert requests[-1] == "/packages/prettier.addon"
        app.open_addon(item.id)
        marker = profile / "addon-data/prettier/invoked"
        assert marker.read_text() == "1.0.1"

        updated = package("1.0.2")
        entry.update(version="1.0.2", sha256=hashlib.sha256(updated).hexdigest(), install_message="")
        publish()
        window._fetch()
        wait_for_job(window)
        with mock.patch.object(addons_window.messagebox, "askokcancel", side_effect=AssertionError("empty warning")):
            window._install(item.id)
            wait_for_job(window)
            assert "SHA-256" in window.status.get()
            assert app.addons.installed()[item.id] == item
            archive_path.write_bytes(updated)
            window._install(item.id)
            wait_for_job(window)
        app.open_addon(item.id)
        assert marker.read_text() == "1.0.2"

        entry.update(version="9.0.0", name="Another publisher's formatter")
        (site / "second.json").write_text(json.dumps({"schema": 3, "addons": [entry]}))
        second = url.replace("catalog.json", "second.json")
        window.select_source(second, subscribe=True)
        wait_for_job(window)
        assert addons.AddonStore(app.addons.root).sources() == (url, second)
        before = requests.copy()
        window._install(item.id)
        window._remove(item.id)
        assert requests == before and app.addons.installed()[item.id].source_url == url
        window.remove_source()
        assert app.addons.sources() == (url,)
        window.select_source(url)
        wait_for_job(window)
        window.remove_source()
        assert not app.addons.sources() and item.id in window.items
        window._remove(item.id)
        assert not app.addons.installed() and marker.exists()
    finally:
        app.quit()
        server.shutdown()
        server.server_close()
        thread.join()


def test_source_index_requires_compatible_metadata_and_resolves_publisher_urls():
    base = vars(release_package("ccg")[0]).copy()
    for field in ("download_url", "source_url", "install_message"):
        del base[field]
    url = "https://lab.example/catalog/addons.json"

    def read(entries, **options):
        document = dict(schema=3, addons=entries) | options
        with mock.patch.object(addons, "fetch", return_value=json.dumps(document)):
            return addons.catalog_from_url(url)

    item = read([base])[base["id"]]
    assert item.source_url == url and item.download_url == url.replace("addons.json", item.asset)
    assert item.install_message == ""
    absolute = "https://cdn.example/releases/latest/tool.addon?download=1"
    direct = read([base | {"download_url": absolute, "source_url": "https://claimed.example"}],
                  download_base_url="https://elsewhere.example/packages")[base["id"]]
    assert direct.download_url == absolute and direct.source_url == url
    assert read([base], download_base_url="https://cdn.example/releases")[base["id"]].download_url == (
        f"https://cdn.example/releases/{item.asset}")
    assert not read([base | {"api_version": addons.ADDON_API_VERSION + 1}])[base["id"]].compatible
    for entries in ([base, base], [base | {"api_version": 0}], [base | {"sha256": ""}],
                    [base | {"download_url": "file:///package.addon"}], [{"name": "Incomplete"}]):
        with pytest.raises(ValueError):
            read(entries)
    with pytest.raises(ValueError, match="schema"):
        read([base], schema=42)


def test_same_id_from_two_sources_cannot_replace_installed_package(tmp_path):
    item, payload = release_package("ccg")
    first, second = (replace(item, source_url=f"https://{host}.example/addons.json")
                     for host in ("first", "second"))
    store = addons.AddonStore(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(addons.AddonStore(tmp_path).install, entry, payload) for entry in (first, second)]
    errors = [task.exception() for task in tasks if task.exception()]
    assert len(errors) == 1 and "another source" in str(errors[0])
    installed = store.installed()[item.id]
    other = second if installed == first else first
    update = replace(other, version="9.0.0", asset="ccg-9.0.0.zip")
    assert not update.update_available(installed)
    assert installed.source_url in update.version_label(installed)
    with pytest.raises(ValueError, match="another source"):
        store.install(update, payload)
    with pytest.raises(ValueError, match="changed"):
        store.remove(other)
    assert store.installed()[item.id] == installed


def test_verified_but_incomplete_archive_keeps_previous_install(tmp_path):
    item, payload = release_package("roi")
    store = addons.AddonStore(tmp_path)
    store.install(item, payload)
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("README.txt", "Missing entrypoint")
    data = buffer.getvalue()
    update = replace(item, version="2.0.0", asset="roi-2.0.0.zip", sha256=hashlib.sha256(data).hexdigest())
    with pytest.raises(ValueError, match="__init__.py"):
        store.install(update, data)
    assert store.installed() == {item.id: item}


def test_published_file_labels_without_install_message_retains_backup_warning():
    item, _ = release_package("file_labels")
    entry = vars(item).copy()
    del entry["install_message"]
    tag = "addons-v1.5.0"
    responses = [
        [{"ref": "refs/tags/" + tag}],
        {"tag_name": tag, "draft": False, "prerelease": False, "assets": [
            {"name": name, "state": "uploaded"} for name in ("addons-v3.json", item.asset)]},
        {"schema": 3, "addons": [entry]},
    ]
    with mock.patch.object(addons, "fetch", side_effect=map(json.dumps, responses)):
        assert "Back up the file before saving." in addons.catalog()[1][item.id].install_message


def test_switching_away_from_slow_source_and_adding_invalid_index(tmp_path):
    from gui_test_support import tk_test_root
    from rfmapping_viewer.addons_window import AddonsWindow

    release = threading.Event()
    finished = threading.Event()
    def slow_official():
        release.wait(4)
        finished.set()
        return "official", {"roi": release_package("roi")[0]}

    url = "https://lab.example/catalog.json"
    store = addons.AddonStore(tmp_path)
    with mock.patch.object(addons, "desktop_catalog", side_effect=slow_official):
        window = AddonsWindow(tk_test_root(), store)
        try:
            with mock.patch.object(addons, "fetch", return_value=b'{"schema":3,"addons":[]}'):
                window.select_source(url, subscribe=True)
                wait_for_job(window)
            assert window.source == url and store.sources() == (url,)
            release.set()
            assert finished.wait(4)
            with mock.patch.object(addons, "fetch", return_value=b"<html>Repository page</html>"):
                window.select_source("https://lab.example/repo", subscribe=True)
                wait_for_job(window)
            assert "must return a JSON catalog" in window.status.get()
            assert window.source == url and window.catalog == {} and store.sources() == (url,)
        finally:
            release.set()
            window.destroy()


def test_static_official_source_updates_installed_releases_and_preserves_warning(tmp_path):
    item, data = release_package("file_labels")
    entry = vars(item).copy()
    for field in ("source_url", "download_url", "install_message"):
        del entry[field]
    with mock.patch.object(addons, "fetch", return_value=json.dumps({"schema": 3, "addons": [entry]})) as fetch:
        tag, items = addons.desktop_catalog()
    fetch.assert_called_once_with(addons.OFFICIAL_API7_CATALOG_URL)
    update = items[item.id]
    assert tag == "" and update.source_url == ""
    assert update.download_url == addons.OFFICIAL_CATALOG_URL.replace("addon_list.json", item.asset)
    assert "Back up the file before saving" in update.install_message
    store = addons.AddonStore(tmp_path)
    store.install(replace(item, version="1.0.0", asset="file_labels-1.0.0.zip"), data)
    assert update.update_available(store.installed()[item.id])
    store.install(update, data)
    assert store.installed()[item.id] == update
    for url in addons.OFFICIAL_CATALOG_URLS:
        assert addons.Addon.parse(vars(update) | {"source_url": url}) == update


def test_official_source_uses_github_or_legacy_static_catalog_on_network_failure():
    with (mock.patch.object(addons, "catalog_from_url", side_effect=OSError("offline")) as static,
          mock.patch.object(addons, "catalog", return_value=("addons-v1.6.0", {}))):
        assert addons.desktop_catalog() == ("addons-v1.6.0", {})
        static.assert_called_once_with(addons.OFFICIAL_API7_CATALOG_URL)
    with (mock.patch.object(addons, "catalog_from_url", side_effect=[OSError("missing"), {}]) as static,
          mock.patch.object(addons, "catalog", side_effect=OSError("offline"))):
        assert addons.desktop_catalog() == ("", {})
        assert static.call_args_list == [mock.call(url) for url in addons.OFFICIAL_CATALOG_URLS]
    with (mock.patch.object(addons, "fetch", return_value=b'{"schema":4}'),
          mock.patch.object(addons, "catalog") as github):
        with pytest.raises(ValueError, match="schema"):
            addons.desktop_catalog()
        github.assert_not_called()


def test_build_example_catalog_and_run_it_on_document_and_welcome(tmp_path):
    from addon_test_support import ROOT
    from gui_test_support import tk_test_root
    from rfmapping_viewer.addon_api import AddonDocument
    from rfmapping_viewer.addon_builder import build_source

    source = ROOT / "python/examples/addon-source/catalog.json"
    output = tmp_path / "site"
    index = build_source(source, output)
    catalog_bytes = index.read_bytes()
    assert build_source(source, output).read_bytes() == catalog_bytes
    with mock.patch.object(addons, "fetch", return_value=catalog_bytes):
        items = addons.catalog_from_url("https://lab.example/tools/addon_list.json")
    item = items["document_info"]
    store = addons.AddonStore(tmp_path / "profile")
    store.install(item, (output / item.asset).read_bytes())
    host = mock.Mock(root=tk_test_root())
    for document, expected in ((None, "Open an RF document"), (AddonDocument(tmp_path / "map.rfmap", "ProbeA", (1, 2)), "Shanks: 1, 2")):
        host.active_document.return_value = document
        window = store.module(item.id).open_tool(host)
        try:
            assert expected in window.winfo_children()[0]["text"]
        finally:
            window.destroy()


def test_builder_preserves_previous_index_on_invalid_path_or_replaced_version(tmp_path):
    from addon_test_support import ROOT
    from rfmapping_viewer.addon_builder import build_source

    source = shutil.copytree(ROOT / "python/examples/addon-source", tmp_path / "authors")
    manifest = source / "catalog.json"
    output = tmp_path / "site"
    index = build_source(manifest, output)
    original = index.read_bytes()
    item = json.loads(original)["addons"][0]
    archive = output / item["asset"]
    original_archive = archive.read_bytes()
    (source / "document_info/__init__.py").write_text("# changed")
    with pytest.raises(ValueError, match="Increase the version"):
        build_source(manifest, output)
    specs = json.loads(manifest.read_bytes())
    specs["document_info"]["files"].append("../catalog.json")
    manifest.write_text(json.dumps(specs))
    with pytest.raises(ValueError, match="invalid package path"):
        build_source(manifest, output)
    assert index.read_bytes() == original and archive.read_bytes() == original_archive


@pytest.mark.parametrize("official_url", addons.OFFICIAL_CATALOG_URLS)
def test_official_url_pasted_in_gui_selects_default_and_exposes_author_guide(tmp_path, official_url):
    from gui_test_support import tk_test_root
    from rfmapping_viewer import addons_window

    store = addons.AddonStore(tmp_path)
    store.add_source(official_url)
    with mock.patch.object(addons, "desktop_catalog", return_value=("", {})) as fetch:
        window = addons_window.AddonsWindow(tk_test_root(), store)
        try:
            wait_for_job(window)
            with mock.patch("tkinter.simpledialog.askstring", return_value=official_url):
                window.add_source()
            wait_for_job(window)
            assert fetch.call_count == 2
            assert window.source == "" and store.sources() == ()
            if window.native_view is None:
                with mock.patch("webbrowser.open") as browser:
                    window._build_sources_menu()
                    window.sources_menu.invoke("Add-on Developer Guide")
                browser.assert_called_once_with(addons_window._DEVELOPER_GUIDE)
        finally:
            window.destroy()
