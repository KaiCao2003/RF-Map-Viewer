"""Discover add-on catalogs and install verified packages into the viewer profile."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import stat
import ssl
import sys
import tempfile
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from itertools import count
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from zipfile import ZipFile

import certifi

REPO = "KaiCao2003/RF-Map-Viewer"
OFFICIAL_CATALOG_URL = "https://research.kaicao.me/static/rfmapping/addon_list.json"
OFFICIAL_API7_CATALOG_URL = urljoin(OFFICIAL_CATALOG_URL, "addons-api7.json")
OFFICIAL_CATALOG_URLS = (OFFICIAL_API7_CATALOG_URL, OFFICIAL_CATALOG_URL)
API = f"https://api.github.com/repos/{REPO}"
DOWNLOAD = f"https://github.com/{REPO}/releases/download"
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
ADDON_API_VERSION = 7
# Leave existing document commands, native menu commands and text editing shortcuts to the platform.
ADDON_SHORTCUT_KEYS = frozenset("BDGIJKLU")
CONTRIBUTION_HOOKS = {"command": "open_tool", "file_labels": "file_labels", "workspace": "activate_workspace",
                      "output_workspace": "open_output"}
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024
MAX_UNPACKED_BYTES = 256 * 1024 * 1024

# Official catalogs published before install_message relied on a warning supplied by the viewer.
_OLD_FILE_LABELS_MESSAGE = (
    "Saving labels changes the RF file itself. Older viewers may ignore the labels "
    "or be unable to open the edited file.\n\nBack up the file before saving. "
    "Uninstalling File Labels leaves saved edits in place. Without a backup, "
    "you’ll need to rerun the original analysis to generate a fresh RF file."
)


def http_url(value: str) -> str:
    if isinstance(value, str) and value and not any(c.isspace() for c in value):
        parts = urlsplit(value)
        if parts.scheme in {"http", "https"} and parts.hostname and parts.username is None:
            return parts._replace(fragment="").geturl()
    raise ValueError("Enter an HTTP or HTTPS URL without embedded credentials.")


def package_asset(addon_id: str, version: str) -> str:
    if not isinstance(addon_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", addon_id):
        raise ValueError("An add-on ID must start with a lowercase letter and use lowercase letters, digits or underscores.")
    if not isinstance(version, str) or not re.fullmatch(VERSION, version):
        raise ValueError("Use a three-part add-on version, for example 1.0.0.")
    return f"{addon_id}-{version}.zip"


@dataclass(frozen=True)
class Addon:
    id: str
    name: str
    description: str
    version: str
    asset: str
    sha256: str
    symbol: str = "puzzlepiece.extension"
    tint: str = "indigo"
    api_version: int = 0  # Receipts written before the contribution API are standalone tools.
    contributes: tuple[str, ...] = ("command",)
    shortcut: str | None = None
    install_message: str = ""
    source_url: str = ""  # Receipts without an origin came from the official catalog.
    download_url: str = ""
    output_enabled: bool = True

    @classmethod
    def parse(cls, value: dict) -> Addon:
        contributes = value.get("contributes", ("command",))
        if not (isinstance(contributes, (list, tuple)) and contributes
                and all(isinstance(name, str) and name for name in contributes)
                and len(set(contributes)) == len(contributes)):
            raise ValueError("Invalid add-on contributions.")
        item = cls(
            id=value["id"], name=value["name"], description=value["description"],
            version=value["version"], asset=value["asset"], sha256=value["sha256"],
            symbol=value.get("symbol", cls.symbol), tint=value.get("tint", cls.tint),
            api_version=value.get("api_version", 0), contributes=tuple(contributes), shortcut=value.get("shortcut"),
            install_message=value.get("install_message", ""), source_url=value.get("source_url", ""),
            download_url=value.get("download_url", ""), output_enabled=value.get("output_enabled", True),
        )
        if not (all(isinstance(v, str) for v in (
                    item.id, item.name, item.description, item.version, item.asset,
                    item.sha256, item.symbol, item.tint, item.install_message, item.source_url, item.download_url))
                and item.name.strip()
                and (item.shortcut is None or isinstance(item.shortcut, str))
                and type(item.output_enabled) is bool
                and type(item.api_version) is int and item.api_version >= 0
                and item.asset == package_asset(item.id, item.version)
                and re.fullmatch(r"[0-9a-f]{64}", item.sha256)):
            raise ValueError("Invalid add-on release metadata.")
        if item.source_url in OFFICIAL_CATALOG_URLS:
            # Both official hosts update the same installed packages, including pre-source receipts.
            item = replace(item, source_url="")
        if not item.source_url and item.id == "file_labels" and item.api_version >= 2 and "install_message" not in value:
            item = replace(item, install_message=_OLD_FILE_LABELS_MESSAGE)
        return item

    @property
    def _requires_package_update(self) -> bool:
        # These releases own an obsolete window roster or write unsigned RF scale metadata.
        return self.version == "1.0.0" and self.id in {"window_sync", "advanced_output"}

    @property
    def compatibility_message(self) -> str:
        if self._requires_package_update:
            return f"Update {self.name} in Add-ons for this viewer."
        return f"{self.name} requires a newer viewer."

    @property
    def compatible(self) -> bool:
        if self._requires_package_update:
            return False
        if self.api_version == 0:
            return self.contributes == ("command",)
        if "output_workspace" in self.contributes and self.api_version < 6:
            return False
        if "workspace" in self.contributes and self.api_version < 3:
            return False
        return self.api_version <= ADDON_API_VERSION and all(name in CONTRIBUTION_HOOKS for name in self.contributes)

    @property
    def shortcut_key(self) -> str | None:
        if self.api_version >= 4 and self.shortcut and self.shortcut.startswith("Primary+"):
            key = self.shortcut.removeprefix("Primary+")
            if key in ADDON_SHORTCUT_KEYS:
                return key.lower()
        return None

    @property
    def version_parts(self):
        return tuple(map(int, self.version.split(".")))

    def update_available(self, installed: Addon | None) -> bool:
        return (installed is not None and self.source_url == installed.source_url
                and self.version_parts > installed.version_parts)

    def version_label(self, installed: Addon | None) -> str:
        if installed is not None and self.source_url != installed.source_url:
            return f"Installed {installed.version} from {installed.source_url or 'the official catalog'}"
        if not self.compatible:
            prefix = f"Installed {installed.version}  ·  " if installed else ""
            if self._requires_package_update:
                return prefix + self.compatibility_message
            return prefix + f"{self.version} requires a newer viewer"
        label = f"Installed {installed.version}" if installed else f"Available {self.version}"
        if self.update_available(installed):
            label += f"  ·  {self.version} available"
        if self.source_url:
            label += f"  ·  {self.source_url}"
        return label


def github_tls_context():
    # Frozen macOS Python's compiled-in CA path can point at the build machine.
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


class _HTTPRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, http_url(newurl))


def fetch(url: str) -> bytes:
    request = Request(http_url(url), headers={"User-Agent": "RF-Map-Viewer-Addons"})
    opener = build_opener(_HTTPRedirects(), HTTPSHandler(context=github_tls_context()))
    with opener.open(request, timeout=30) as response:
        data = response.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise ValueError("Add-on download exceeds 64 MiB.")
    return data


def catalog_from_url(url: str) -> dict[str, Addon]:
    """Resolve package URLs against the subscribed index, including release-asset redirects."""
    url = http_url(url)
    try:
        payload = json.loads(fetch(url))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("The source URL must return a JSON catalog.") from exc
    if not isinstance(payload, dict) or type(payload.get("schema")) is not int or payload["schema"] != 3:
        raise ValueError("Expected an add-on catalog with schema 3.")
    if not isinstance(payload.get("addons"), list):
        raise ValueError("The catalog must contain an addons list.")
    base = url
    if "download_base_url" in payload:
        directory = payload["download_base_url"]
        if not isinstance(directory, str) or not directory.strip():
            raise ValueError("Invalid download_base_url in add-on catalog.")
        parts = urlsplit(http_url(urljoin(url, directory)))
        base = parts._replace(path=parts.path.rstrip("/") + "/", query="", fragment="").geturl()
    required = {"id", "version", "name", "description", "sha256", "api_version", "contributes"}
    items = {}
    for entry in payload["addons"]:
        if not isinstance(entry, dict) or not required <= entry.keys():
            raise ValueError("Add-on catalog entry is missing required metadata.")
        location = entry.get("download_url", entry.get("asset"))
        if not isinstance(location, str) or not location.strip():
            raise ValueError(f"Missing download URL for {entry['id']}.")
        if type(entry["api_version"]) is not int or entry["api_version"] < 1:
            raise ValueError("Source packages must declare a positive api_version.")
        # Keep remote names out of profile paths. A URL like latest/prettier.addon can serve many versions.
        item = Addon.parse(dict(
            entry, asset=package_asset(entry["id"], entry["version"]),
            source_url=url, download_url=http_url(urljoin(base, location)),
        ))
        if item.id in items:
            raise ValueError(f"Duplicate add-on ID in source: {item.id}")
        items[item.id] = item
    return items


def desktop_catalog() -> tuple[str, dict[str, Addon]]:
    try:
        return "", catalog_from_url(OFFICIAL_API7_CATALOG_URL)
    except OSError:
        pass
    try:
        return catalog()
    except OSError:
        return "", catalog_from_url(OFFICIAL_CATALOG_URL)


def catalog() -> tuple[str, dict[str, Addon]]:
    # GitHub's repository-wide releases list can lag behind the published tag.
    refs = json.loads(fetch(f"{API}/git/matching-refs/tags/addons-v"))
    versions = []
    for ref in refs:
        match = re.fullmatch(f"refs/tags/addons-v({VERSION})", ref["ref"])
        if match:
            versions.append(tuple(map(int, match[1].split("."))))
    for version in sorted(versions, reverse=True):
        tag = "addons-v" + ".".join(map(str, version))
        try:
            release = json.loads(fetch(f"{API}/releases/tags/{tag}"))
            if release["draft"] or release["prerelease"] or release["tag_name"] != tag:
                continue
            published_assets = release["assets"]
            assets = {asset["name"] for asset in published_assets if asset["state"] == "uploaded"}
            # During publication the smaller compatibility index may finish uploading first.
            names = {asset["name"] for asset in published_assets}
            catalogs = (("addons-api7.json", 3), ("addons-v3.json", 3), ("addons-v2.json", 2), ("addons.json", 1))
            catalog_name, schema = next((index for index in catalogs if index[0] in names), ("addons.json", 1))
            if catalog_name not in assets:
                continue
            payload = json.loads(fetch(f"{DOWNLOAD}/{tag}/{catalog_name}"))
        except HTTPError as error:
            if error.code == 404:  # The release or its catalog may still be publishing.
                continue
            raise
        if payload["schema"] != schema:
            raise ValueError("This catalog needs a newer RF Map Viewer.")
        entries = [Addon.parse(dict(entry, source_url="", download_url="")) for entry in payload["addons"]]
        if all(item.asset in assets for item in entries):
            by_id = {item.id: item for item in entries}
            if len(by_id) != len(entries):
                raise ValueError("Duplicate add-on ID in release catalog.")
            return tag, by_id
    raise ValueError("No published add-on catalog is available.")


class AddonStore:
    _namespaces = count()

    def __init__(self, root: Path):
        self.root = root
        self._database = root / "sources.sqlite3"
        self._loaded = {}
        self._runtime = None
        # Each store extracts into its own directory. Its relative imports must use the same package.
        self._namespace = next(self._namespaces)

    @contextmanager
    def _profile_transaction(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._database)) as db, db:
            # Serialize source ownership checks and receipt replacements across viewer processes.
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS sources (url TEXT PRIMARY KEY)")
            yield db

    def sources(self) -> tuple[str, ...]:
        if not self._database.is_file():
            return ()
        with closing(sqlite3.connect(self._database)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'sources'").fetchone():
                return ()  # A different process is still creating the profile.
            return tuple(url for url, in db.execute(
                "SELECT url FROM sources WHERE url NOT IN (?, ?) ORDER BY rowid", OFFICIAL_CATALOG_URLS
            ))

    def add_source(self, url: str) -> None:
        with self._profile_transaction() as db:
            db.execute("INSERT OR IGNORE INTO sources VALUES (?)", (http_url(url),))

    def remove_source(self, url: str) -> None:
        with self._profile_transaction() as db:
            db.execute("DELETE FROM sources WHERE url = ?", (http_url(url),))

    def installed(self) -> dict[str, Addon]:
        result = {}
        for path in sorted(self.root.glob("*/installed.json")):
            try:
                item = Addon.parse(json.loads(path.read_text(encoding="utf-8")))
                if path.parent.name == item.id and (path.parent / item.asset).is_file():
                    result[item.id] = item
            except (KeyError, ValueError, TypeError, OSError):
                continue
        return result

    def install_local(self, catalog: Path, key: str) -> Addon:
        """Install a release-format ZIP next to its schema 3 index, without network access."""
        catalog = catalog.expanduser().resolve()
        payload = json.loads(catalog.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema") != 3 or not isinstance(payload.get("addons"), list):
            raise ValueError("Expected a schema 3 add-on catalog.")
        entries = {}
        for entry in payload["addons"]:
            item = Addon.parse(dict(entry, source_url=catalog.as_uri(), download_url=""))
            if item.id in entries:
                raise ValueError(f"Duplicate add-on ID in catalog: {item.id}")
            entries[item.id] = item
        if key not in entries:
            raise ValueError(f"The catalog has no add-on named {key}.")
        item = entries[key]
        archive = catalog.parent / item.asset
        with archive.open("rb") as file:
            content = file.read(MAX_DOWNLOAD_BYTES + 1)
        if len(content) > MAX_DOWNLOAD_BYTES:
            raise ValueError("Add-on archive exceeds 64 MiB.")
        self.install(item, content)
        return item

    def install(self, item: Addon, content: bytes) -> None:
        if not item.compatible:
            raise ValueError(item.compatibility_message)
        if hashlib.sha256(content).hexdigest() != item.sha256:
            raise ValueError(f"Downloaded file failed SHA-256 verification: {item.name}")
        directory = self.root / item.id
        directory.mkdir(parents=True, exist_ok=True)
        # Publish the receipt last. A failed update leaves the previous version usable.
        with tempfile.TemporaryDirectory(dir=directory) as scratch:
            package = Path(scratch) / item.asset
            package.write_bytes(content)
            with ZipFile(package) as archive:
                _check_archive(archive)
                if archive.testzip() is not None:
                    raise ValueError("Corrupt file in add-on archive.")
            receipt = Path(scratch) / "installed.json"
            with self._profile_transaction():
                current = self.installed().get(item.id)
                if current is not None:
                    if current.source_url != item.source_url:
                        raise ValueError(f"{item.id} is installed from another source.")
                    if (current.version_parts > item.version_parts
                            or (current.version == item.version and current.sha256 != item.sha256)):
                        raise ValueError(f"Replacing {item.id} requires a newer package version.")
                receipt.write_text(json.dumps(asdict(replace(item, output_enabled=current.output_enabled if current else True))),
                                   encoding="utf-8")
                os.replace(package, directory / item.asset)
                os.replace(receipt, directory / receipt.name)

    def set_output_enabled(self, item: Addon, enabled: bool) -> None:
        with self._profile_transaction():
            if self.installed().get(item.id) != item or "output_workspace" not in item.contributes:
                raise ValueError("The output workspace changed. Refresh Add-ons.")
            directory = self.root / item.id
            with tempfile.TemporaryDirectory(dir=directory) as scratch:
                receipt = Path(scratch) / "installed.json"
                receipt.write_text(json.dumps(asdict(replace(item, output_enabled=enabled))), encoding="utf-8")
                os.replace(receipt, directory / receipt.name)

    def remove(self, item: Addon) -> None:
        directory = self.root / item.id
        with self._profile_transaction():
            current = self.installed().get(item.id)
            if current is not None and current != item:
                raise ValueError(f"{item.name} changed. Refresh Add-ons before removing it.")
            (directory / "installed.json").unlink(missing_ok=True)
            for path in directory.glob(f"{item.id}-*.zip"):
                path.unlink(missing_ok=True)

    def module(self, key: str):
        item = self.installed().get(key)
        if item is None:
            raise ValueError("Install this add-on in Utilities → Add-ons first.")
        return self.load_module(item)

    def load_module(self, item: Addon):
        if not item.compatible:
            raise ValueError(item.compatibility_message)
        name = f"_rfmap_addon_{self._namespace}_{item.id}_{item.sha256}"
        if name in self._loaded:
            return self._loaded[name]
        archive_path = self.root / item.id / item.asset
        # Swift and Python share receipts. Verify again before importing installed code.
        with archive_path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != item.sha256:
                raise ValueError(f"Installed package failed verification: {item.name}")
            handle.seek(0)
            if self._runtime is None:
                self._runtime = tempfile.TemporaryDirectory(prefix="rfmap-addons-")
            package = Path(self._runtime.name) / name
            with ZipFile(handle) as archive:
                _check_archive(archive)
                archive.extractall(package)
        spec = importlib.util.spec_from_file_location(name, package / "__init__.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(name, None)
            raise
        self._loaded[name] = module
        return module


def _check_archive(archive: ZipFile) -> None:
    members = archive.infolist()
    if "__init__.py" not in archive.namelist():
        raise ValueError("Add-on ZIP needs __init__.py at its root.")
    if sum(member.file_size for member in members) > MAX_UNPACKED_BYTES:
        raise ValueError("Unpacked add-on exceeds 256 MiB.")
    for member in members:
        path = PurePosixPath(member.filename)
        if (path.is_absolute() or ".." in path.parts or "\\" in member.filename
                or PureWindowsPath(member.filename).drive or stat.S_ISLNK(member.external_attr >> 16)):
            raise ValueError(f"Invalid path in add-on archive: {member.filename}")
