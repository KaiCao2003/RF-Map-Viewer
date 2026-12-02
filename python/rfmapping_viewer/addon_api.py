"""Versioned Python desktop host services and dispatch for installed add-ons."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from rfmapping_viewer.addons import Addon

if TYPE_CHECKING:
    import tkinter as tk
    from rfmapping_viewer.viewer_state import ViewerSyncState
    from rfmapping_viewer.settings import ViewerSettings
    from rfmapping_viewer.export_inputs import FrozenFileIdentity


@dataclass(frozen=True)
class AddonDocument:
    path: Path
    probe_name: str | None = None
    shank_ids: tuple[int, ...] = ()
    file_labels: tuple[str, ...] | None = None
    source_identity: FrozenFileIdentity | None = None


class WorkspaceDocument:
    """A live document view. Two tabs showing the same file have different handles."""

    def __init__(self, viewer):
        self._viewer = viewer

    @property
    def parent(self):
        return self._viewer.winfo_toplevel()

    @property
    def path(self) -> Path:
        return self._viewer.data.path

    @property
    def labels(self) -> tuple[str, ...]:
        return self._viewer.file_labels

    @property
    def unit_ids(self) -> tuple[int, ...]:
        return tuple(self._viewer.data.unit_pool)

    @property
    def visible_unit_ids(self) -> tuple[int, ...]:
        return tuple(self._viewer._local_visible_unit_ids())

    @property
    def grid_axes(self):
        data = self._viewer.data
        return tuple(data.x_positions), tuple(data.y_positions)

    def capture(self) -> ViewerSyncState:
        return self._viewer._capture_pairing_state()

    def apply(self, state: ViewerSyncState, fields: frozenset[str] | None = None):
        if fields == frozenset({"timeline_scroll"}):
            self._viewer._apply_pairing_scroll_fraction(state.timeline_scroll_fraction)
        elif fields is None:
            self._viewer._apply_pairing_state(state)
        else:
            self._viewer._apply_pairing_state(state, fields)

    def apply_settings(self, settings: ViewerSettings):
        self._viewer._apply_viewer_settings(settings, persist=False, broadcast=False)

    def select_unit(self, unit_id: int, unavailable: bool = False):
        self._viewer._set_workspace_unit(unit_id, unavailable=unavailable)

    def restore_selection(self):
        self._viewer._restore_local_unit_selection()

    def refresh_units(self):
        self._viewer._sync_unit_combo()


class WorkspaceSession(Protocol):
    def open_tool(self):
        """Used when the workspace also contributes a command."""
        ...

    def event(self, event: str, document: WorkspaceDocument | None, value=None) -> None: ...
    def navigation_units(self, document: WorkspaceDocument) -> Sequence[int] | None: ...
    def toolbar_action(self, document: WorkspaceDocument) -> tuple[str, bool, str] | None: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class AddonHost:
    root: tk.Tk
    data_dir: Path
    active_document: Callable[[], AddonDocument | None]
    refresh_labels: Callable[[], None]
    open_crosscorrelogram: Callable
    open_roi_annotation: Callable
    labels_saved: Callable[[Path], None]
    workspace_documents: Callable[[], tuple[WorkspaceDocument, ...]]
    active_workspace_document: Callable[[], WorkspaceDocument | None]
    refresh_workspace_controls: Callable[[], None]


class AddonRuntime:
    def __init__(self, application, active_document, refresh_labels):
        self.application = application
        self.store = application.addons
        self.active_document = active_document
        self.refresh_labels = refresh_labels
        self._sessions: dict[str, tuple[Addon, WorkspaceSession]] = {}
        self._providers: tuple[Addon, ...] | None = None

    def refresh_providers(self):
        """Pick up new receipts after an install, update, or uninstall."""
        installed = self.store.installed()
        self._providers = tuple(
            item for item in installed.values()
            if item.compatible and "file_labels" in item.contributes
        )

        for key, (item, session) in list(self._sessions.items()):
            if installed.get(key) != item:
                # Detach before restoring views. Their redraws can reenter workspace hooks.
                del self._sessions[key]
                try:
                    session.close()
                except Exception:
                    logging.getLogger(__name__).exception("Cannot close workspace add-on %s", key)
        for item in installed.values():
            if item.compatible and "workspace" in item.contributes and item.id not in self._sessions:
                try:
                    session = self.store.load_module(item).activate_workspace(self._host(item))
                    self._sessions[item.id] = (item, session)
                except Exception:
                    logging.getLogger(__name__).exception("Cannot activate workspace add-on %s", item.id)

    def _workspace_hooks(self):
        if self._providers is None:
            self.refresh_providers()
        return self._sessions.values()

    def event(self, event: str, document: WorkspaceDocument | None, value=None):
        for item, session in self._workspace_hooks():
            try:
                session.event(event, document, value)
            except Exception:
                logging.getLogger(__name__).exception("Cannot dispatch %s to %s", event, item.id)

    def navigation_units(self, document: WorkspaceDocument):
        for item, session in self._workspace_hooks():
            try:
                units = session.navigation_units(document)
                if units is not None:
                    return units
            except Exception:
                logging.getLogger(__name__).exception("Cannot get navigation units from %s", item.id)
        return None

    def toolbar_actions(self, document: WorkspaceDocument):
        actions = []
        for item, session in self._workspace_hooks():
            if "command" in item.contributes:
                try:
                    action = session.toolbar_action(document)
                    if action is not None:
                        label, enabled, status = action
                        actions.append((item.id, label, enabled, status))
                except Exception:
                    logging.getLogger(__name__).exception("Cannot get toolbar action from %s", item.id)
        return actions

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
            self.application.labels_saved, self.application.workspace_documents,
            self.application.active_workspace_document, self.application.refresh_workspace_controls,
        )

    def open_command(self, key: str):
        item = self.store.installed().get(key)
        if item is None:
            raise ValueError("Install this add-on in Utilities → Add-ons first.")
        if not item.compatible:
            raise ValueError(f"{item.name} requires a newer viewer.")
        if "command" not in item.contributes:
            raise ValueError(f"{item.name} has no menu command.")
        if "workspace" in item.contributes:
            session = self._sessions.get(key)
            if session is None or session[0] != item:
                self.refresh_providers()
            if key not in self._sessions:
                raise ValueError(f"Could not activate {item.name}.")
            return self._sessions[key][1].open_tool()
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
