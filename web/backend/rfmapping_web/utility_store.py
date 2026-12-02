"""Per-user subscriptions to verified official utility releases."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from zipfile import BadZipFile

from fastapi import FastAPI, HTTPException, Request, Response

from . import release_addons as releases
from .config import Settings

TOOLS = ("ccg", "roi", "companions")
PROFILE_COOKIE = "rfmapping_utility_profile"


class UtilityStore:
    def __init__(self, settings: Settings):
        self.root = Path(os.environ.get("RFMAPPING_UTILITY_ROOT", settings.gate_db_path.parent / "rfmapping-utilities"))
        self.catalog_source = releases.catalog
        self.download = releases.fetch
        self._catalog = None
        self._checked = 0.0
        self._catalog_lock = threading.Lock()

    def profile(self, request: Request) -> Path:
        username = getattr(request.state, "rf_authenticated_user", None)
        if username:
            subject = "account/" + username
        else:
            session = getattr(request.state, "rf_browser_session", None)
            if not session:
                raise HTTPException(401, "Sign in to use utilities.")
            browser = request.cookies.get(PROFILE_COOKIE, "")
            if not re.fullmatch(r"[a-f0-9]{64}", browser):
                browser = session
            request.state.rf_utility_browser = browser
            subject = "browser/" + browser
        return self.root / "profiles" / hashlib.sha256(subject.encode()).hexdigest()

    def catalog(self, refresh: bool = False) -> tuple[str, dict[str, releases.Addon]]:
        with self._catalog_lock:
            if refresh or self._catalog is None or time.monotonic() - self._checked >= 300:
                try:
                    self._catalog = self.catalog_source()
                except (URLError, TimeoutError, KeyError, ValueError) as exc:
                    raise HTTPException(502, "Could not refresh the GitHub utility catalog.") from exc
                self._checked = time.monotonic()
            return self._catalog

    @staticmethod
    def receipt(profile: Path, key: str) -> Path:
        if key not in TOOLS:
            raise HTTPException(404, "Unknown utility.")
        return profile / "installed" / f"{key}.json"

    def installed(self, profile: Path, key: str) -> releases.Addon | None:
        receipt = self.receipt(profile, key)
        try:
            return releases.Addon.parse(json.loads(receipt.read_bytes()))
        except FileNotFoundError:
            return None

    def package(self, item: releases.Addon) -> Path:
        return self.root / "packages" / item.sha256 / item.id / item.asset

    def install(self, request: Request, key: str):
        profile = self.profile(request)
        receipt = self.receipt(profile, key)
        tag, entries = self.catalog()
        item = entries.get(key)
        if item is None:
            raise HTTPException(404, "This utility is unavailable in the current release.")
        previous = self.installed(profile, key)
        if previous and previous.version_parts > item.version_parts:
            return
        package = self.package(item)
        if not self.verified(package, item):
            store = releases.AddonStore(package.parent.parent)
            try:
                store.install(item, self.download(f"{releases.DOWNLOAD}/{tag}/{item.asset}"))
            except (URLError, TimeoutError, ValueError, BadZipFile, KeyError) as exc:
                raise HTTPException(502, "Could not download or verify the utility package.") from exc
        receipt.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with TemporaryDirectory(dir=receipt.parent) as staging:
            staged = Path(staging) / receipt.name
            staged.write_text(json.dumps(asdict(item)), encoding="utf-8")
            os.replace(staged, receipt)

    @staticmethod
    def verified(package: Path, item: releases.Addon) -> bool:
        try:
            with package.open("rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
        except FileNotFoundError:
            return False
        return digest == item.sha256

    def require(self, request: Request, key: str) -> Path:
        item = self.installed(self.profile(request), key)
        if item is None:
            raise HTTPException(409, "Install this utility from Add-ons first.")
        package = self.package(item)
        if not self.verified(package, item):
            raise HTTPException(409, "The installed utility package failed verification.")
        return package


def register_store_routes(app: FastAPI, store: UtilityStore):
    @app.get("/api/utilities/catalog")
    def catalog(request: Request, response: Response, refresh: bool = False):
        profile = store.profile(request)
        _, entries = store.catalog(refresh)
        items = []
        for key in TOOLS:
            installed = store.installed(profile, key)
            item = entries.get(key) or installed
            if item:
                items.append(dict(id=key, name=item.name, description=item.description,
                                  version=item.version, installedVersion=installed.version if installed else None,
                                  updateAvailable=item.update_available(installed)))
        browser = getattr(request.state, "rf_utility_browser", None)
        if browser and request.cookies.get(PROFILE_COOKIE) != browser:
            response.set_cookie(PROFILE_COOKIE, browser, max_age=365 * 86400, httponly=True,
                                secure=request.url.scheme == "https", samesite="strict", path="/rfmapping")
        response.headers["Cache-Control"] = "private, no-store"
        return {"items": items}

    @app.post("/api/utilities/{key}/install", status_code=204)
    def install(request: Request, key: str):
        store.install(request, key)
        return Response(status_code=204)

    @app.delete("/api/utilities/{key}", status_code=204)
    def remove(request: Request, key: str):
        store.receipt(store.profile(request), key).unlink(missing_ok=True)
        return Response(status_code=204)
