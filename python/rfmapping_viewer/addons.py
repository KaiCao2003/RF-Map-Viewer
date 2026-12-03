"""Discover official release assets and load the add-ons the user installed."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
import ssl
import tempfile
from dataclasses import asdict, dataclass
from itertools import count
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

import certifi

REPO = "KaiCao2003/RF-Map-Viewer"
API = f"https://api.github.com/repos/{REPO}"
DOWNLOAD = f"https://github.com/{REPO}/releases/download"
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
ADDON_API_VERSION = 4
# Leave existing document commands, native menu commands and text editing shortcuts to the platform.
ADDON_SHORTCUT_KEYS = frozenset("BDGIJKLU")
CONTRIBUTION_HOOKS = {"command": "open_tool", "file_labels": "file_labels", "workspace": "activate_workspace"}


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
        )
        if not (all(isinstance(v, str) for v in (
                    item.id, item.name, item.description, item.version, item.asset,
                    item.sha256, item.symbol, item.tint))
                and (item.shortcut is None or isinstance(item.shortcut, str))
                and type(item.api_version) is int and item.api_version >= 0
                and re.fullmatch(r"[a-z][a-z0-9_]*", item.id)
                and re.fullmatch(VERSION, item.version)
                and item.asset == f"{item.id}-{item.version}.zip"
                and re.fullmatch(r"[0-9a-f]{64}", item.sha256)):
            raise ValueError("Invalid add-on release metadata.")
        return item

    @property
    def _uses_legacy_groups(self):
        # Window Sync 1.0.0 maintains a separate roster predating shared document groups.
        return self.id == "window_sync" and self.version == "1.0.0"

    @property
    def compatibility_message(self) -> str:
        if self._uses_legacy_groups:
            return "Update Window Sync in Add-ons for this viewer."
        return f"{self.name} requires a newer viewer."

    @property
    def compatible(self) -> bool:
        if self._uses_legacy_groups:
            return False
        if self.api_version == 0:
            return self.contributes == ("command",)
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
        return installed is not None and self.version_parts > installed.version_parts

    def version_label(self, installed: Addon | None) -> str:
        if not self.compatible:
            prefix = f"Installed {installed.version}  ·  " if installed else ""
            if self._uses_legacy_groups:
                return prefix + self.compatibility_message
            return prefix + f"{self.version} requires a newer viewer"
        if installed is None:
            return f"Available {self.version}"
        label = f"Installed {installed.version}"
        if self.update_available(installed):
            label += f"  ·  {self.version} available"
        return label


def github_tls_context():
    # Frozen macOS Python's compiled-in CA path can point at the build machine.
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


def fetch(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "RF-Map-Viewer-Addons"})
    with urlopen(request, timeout=30, context=github_tls_context()) as response:
        return response.read()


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
            catalogs = (("addons-v3.json", 3), ("addons-v2.json", 2), ("addons.json", 1))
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
        entries = [Addon.parse(item) for item in payload["addons"]]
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
        self._loaded = {}
        self._runtime = None
        # Each store extracts into its own directory. Its relative imports must use the same package.
        self._namespace = next(self._namespaces)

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
                archive.getinfo("__init__.py")
            receipt = Path(scratch) / "installed.json"
            receipt.write_text(json.dumps(asdict(item)), encoding="utf-8")
            os.replace(package, directory / item.asset)
            os.replace(receipt, directory / receipt.name)

    def remove(self, item: Addon) -> None:
        directory = self.root / item.id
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
