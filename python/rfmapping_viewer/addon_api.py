"""Versioned Python desktop host services and dispatch for installed add-ons."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from rfmapping_viewer.addons import Addon

if TYPE_CHECKING:
    import tkinter as tk
    from rfmapping_viewer.export_inputs import FrozenFileIdentity


@dataclass(frozen=True)
class AddonDocument:
    path: Path
    probe_name: str | None = None
    shank_ids: tuple[int, ...] = ()
    file_labels: tuple[str, ...] | None = None
    source_identity: FrozenFileIdentity | None = None


@dataclass(frozen=True)
class AddonHost:
    root: tk.Tk
    data_dir: Path
    active_document: Callable[[], AddonDocument | None]
    refresh_labels: Callable[[], None]
    open_crosscorrelogram: Callable
    open_roi_annotation: Callable
    labels_saved: Callable[[Path], None]


class AddonRuntime:
    def __init__(self, application, active_document, refresh_labels):
        self.application = application
        self.store = application.addons
        self.active_document = active_document
        self.refresh_labels = refresh_labels
        self._providers: tuple[Addon, ...] | None = None

    def refresh_providers(self):
        """Pick up new receipts after an install, update, or uninstall."""
        self._providers = tuple(
            item for item in self.store.installed().values()
            if item.compatible and "file_labels" in item.contributes
        )

    @property
    def has_label_providers(self):
        if self._providers is None:
            self.refresh_providers()
        return bool(self._providers)

    def _host(self, item: Addon) -> AddonHost:
        data_dir = self.store.root.parent / "addon-data" / item.id
        data_dir.mkdir(parents=True, exist_ok=True)
        return AddonHost(
            self.application.root, data_dir, self.active_document, self.refresh_labels,
            self.application.open_crosscorrelogram, self.application.open_roi_annotation,
            self.application.labels_saved,
        )

    def open_command(self, key: str):
        item = self.store.installed().get(key)
        if item is None:
            raise ValueError("Install this add-on in Utilities → Add-ons first.")
        if "command" not in item.contributes:
            raise ValueError(f"{item.name} has no menu command.")
        module = self.store.load_module(item)
        host = self._host(item) if item.api_version else self.application
        return module.open_tool(host)

    def file_labels(self, document: AddonDocument) -> tuple[str, ...]:
        if self._providers is None:
            self.refresh_providers()
        labels = []
        for item in self._providers:
            try:
                module = self.store.load_module(item)
                values = module.file_labels(self._host(item), document)
                if not (isinstance(values, (list, tuple)) and all(isinstance(s, str) for s in values)):
                    raise TypeError("file_labels must return a sequence of text labels")
                labels.extend(text for value in values if (text := value.strip()))
            except Exception:
                # A broken extension must leave the recording and other providers usable.
                logging.getLogger(__name__).exception("Cannot display file labels from %s", item.id)
        return tuple(dict.fromkeys(labels))
