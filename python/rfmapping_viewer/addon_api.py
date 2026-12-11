"""Versioned Python desktop host services and dispatch for installed add-ons."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np

from rfmapping_viewer.addons import Addon
from rfmapping_viewer.basic_sync import BasicWindowSync
from rfmapping_viewer.constants import PAIR_SYNC_ALL_FIELDS
from rfmapping_viewer.workspace_events import WorkspaceEvent, WorkspaceEventKind, WorkspaceToolbarAction

if TYPE_CHECKING:
    import tkinter as tk
    from rfmapping_viewer.viewer_state import ViewerSyncState
    from rfmapping_viewer.settings import ViewerSettings
    from rfmapping_viewer.export_inputs import FrozenFileIdentity
    from rfmapping_viewer.plot_viewmodel import DisplayedRFMap


@dataclass(frozen=True)
class AddonDocument:
    path: Path
    probe_name: str | None = None
    shank_ids: tuple[int, ...] = ()
    file_labels: tuple[str, ...] | None = None
    source_identity: FrozenFileIdentity | None = None
    selected_unit_id: int | None = None
    tuning_path: Path | None = None
    probe_positions_path: Path | None = None
    probe_channels_path: Path | None = None
    waveform_manifest_path: Path | None = None


@dataclass(frozen=True)
class RFSelection:
    source: FrozenFileIdentity
    unit_id: int
    time_range_s: tuple[float, float]


class WorkspaceGroup:
    """Stable, read-only identity and presentation of a document group."""
    def __init__(self, group):
        self._group = group

    @property
    def name(self) -> str:
        return self._group.name

    @property
    def color(self) -> str:
        return self._group.color


class WorkspaceDocument:
    """A live document view. Two tabs showing the same file have different handles."""

    def __init__(self, viewer):
        self._viewer = viewer
        self._event_baseline: ViewerSyncState | None = None

    @property
    def parent(self):
        return self._viewer.winfo_toplevel()

    @property
    def path(self) -> Path:
        return self._viewer.data.path

    def recording_context(self) -> AddonDocument | None:
        """Snapshot this view's selection and already-loaded companion paths, without I/O."""
        return self._viewer._addon_document() if self._ready else None

    def displayed_rf_map(self) -> DisplayedRFMap | None:
        """Project this view's selected local unit using its current RF display settings."""
        return self._viewer.displayed_rf_map() if self._ready else None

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

    @property
    def time_bin_edges(self) -> tuple[float, ...]:
        return tuple(self._viewer.data.time_bin_edges)

    def rf_selection(self) -> RFSelection:
        viewer = self._viewer
        unit_id = self.selected_unit_id
        if unit_id is None or unit_id not in viewer.data.unit_pool:
            raise ValueError("Select a unit in this document.")
        if viewer.rf_subtract_var.get():
            raise ValueError("Turn off RF subtraction to detect a single response window.")
        if viewer.data.presentation_counts is None:
            raise ValueError("This RF file has no stimulus presentation counts.")
        start, end = viewer._source_bins_for_time_controls()
        edges = viewer.data.time_bin_edges
        return RFSelection(viewer.data.source_identity, unit_id, (edges[start], edges[end + 1]))

    def rf_detection_input(self):
        """Capture one native count map and its horizontal period in source units."""
        selection = self.rf_selection()
        data = self._viewer.data
        source = data.rf_map_by_unit_id(selection.unit_id)
        period = None
        axes = data.spatial_axes
        if axes.span is not None and np.isclose(axes.span, 360., rtol=0, atol=1e-6) and source.n_x > 1:
            x = source.x_positions
            if axes.x_unit in ("°", ""):
                period = 360.
            else:
                period = float(abs(x[-1] - x[0]) + (abs(x[1] - x[0]) + abs(x[-1] - x[-2])) / 2)
        return selection, source.sum(*selection.time_range_s), period

    def set_rf_overlay(self, selection: RFSelection, mask, center, overlap=None):
        """Preview a native 2-D detection on this document's RF map."""
        if selection != self.rf_selection():
            raise ValueError("The selected unit or RF time window changed.")
        shape = (self._viewer.data.n_y, self._viewer.data.n_x)
        mask, center = np.asarray(mask, dtype=bool), np.asarray(center, dtype=bool)
        if mask.shape != shape or center.shape != shape or np.any(center & ~mask):
            raise ValueError("RF mask and center must match the native grid.")
        flags = mask.astype(np.uint8)
        if overlap is not None:
            overlap = np.asarray(overlap, dtype=bool)
            if overlap.shape != shape or np.any(overlap & ~mask):
                raise ValueError("Overlap must be contained in the selected RF.")
            flags[overlap] = 2
        centers = np.argwhere(center)
        self._viewer._rf_detection_overlay = selection, flags, centers
        if bridge := getattr(self._viewer, "native_detection", None):
            bridge.publish(selection, flags, centers)
        if self._viewer._active_tab_key() != "rf":
            self._viewer._select_tab_key("rf")
        self._viewer._schedule_redraw()

    def clear_rf_overlay(self):
        if self._viewer._rf_detection_overlay is not None:
            self._viewer._rf_detection_overlay = None
            if bridge := getattr(self._viewer, "native_detection", None):
                bridge.publish()
            if self._ready:
                self._viewer._schedule_redraw()

    @property
    def _ready(self) -> bool:
        viewer = self._viewer
        return viewer._viewer_ready and not viewer._quitting and not viewer.workspace.closing

    @property
    def tab_group(self) -> WorkspaceGroup | None:
        if self._ready and (group := self._viewer.workspace.membership.get(self._viewer)) is not None:
            return group.handle
        return None

    def group_documents(self) -> tuple[WorkspaceDocument, ...]:
        """Return ready members of this group, or the ungrouped tabs in this window."""
        if not self._ready:
            return ()
        viewer = self._viewer
        window = viewer.workspace
        group = window.membership.get(viewer)
        windows = (window,) if group is None else dict.fromkeys(page.workspace for page in viewer._app_root._rfm_viewer_windows)
        return tuple(page.workspace_document for space in windows for page in space.pages
                     if window.membership.get(page) is group and page.workspace_document._ready)

    def metadata_value(self, key: str) -> str | int | float | bool | None:
        """Read an immutable scalar from the currently loaded RF header."""
        value = self._viewer.data.metadata.get(key) if self._ready else None
        return value if isinstance(value, (str, int, float, bool)) else None

    def activate(self) -> bool:
        if not self._ready:
            return False
        window = self._viewer.workspace
        window.deiconify()
        window.lift()
        window.select(self._viewer)
        return True

    @property
    def selected_unit_id(self) -> int | None:
        return self._viewer._selected_unit_id_value() if self._ready else None

    def can_select_unit(self, unit_id: int) -> bool:
        if not self._ready:
            return False
        viewer = self._viewer
        if viewer._addon_navigation_state is not None:
            return unit_id in viewer._addon_navigation_state[1]
        return (unit_id in viewer._unit_combo_unit_ids and viewer._local_unit_index(unit_id) is not None
                and viewer._local_unit_is_visible(unit_id))

    def select_visible_unit(self, unit_id: int) -> bool:
        if not self.can_select_unit(unit_id):
            return False
        if unit_id != self.selected_unit_id:
            self._viewer._set_workspace_unit(unit_id)
            self._viewer._publish_pairing_state_if_changed()
        return True

    def capture(self) -> ViewerSyncState:
        return self._viewer._capture_pairing_state()

    def _remember_synced_view(self):
        # Applying another window's state is silent. A later user edit must
        # compare against this document's clamped state, even if they undo it.
        if self._event_baseline is not None:
            self._event_baseline = self.capture()

    def apply(self, state: ViewerSyncState, fields: frozenset[str] | None = None):
        fields = state.sync_fields if fields is None else fields & state.sync_fields
        if not fields:
            return
        if fields == frozenset({"timeline_scroll"}):
            self._viewer._apply_pairing_scroll_fraction(state.timeline_scroll_fraction)
            if self._event_baseline is not None:
                self._event_baseline = replace(
                    self._event_baseline, timeline_scroll_fraction=self._viewer._timeline_scroll_fraction,
                )
        else:
            self._viewer._apply_pairing_state(state, fields)
            self._remember_synced_view()

    def apply_settings(self, settings: ViewerSettings):
        self._viewer._apply_viewer_settings(settings.for_synced_window(self._viewer.settings),
                                           persist=False, broadcast=False, fields=frozenset(settings.sync_fields))
        self._remember_synced_view()

    def select_unit(self, unit_id: int, unavailable: bool = False):
        if "unit" in self._viewer.settings.sync_fields:
            self._viewer._set_workspace_unit(unit_id, unavailable=unavailable)
            self._remember_synced_view()
        else:
            self.restore_selection()

    def restore_selection(self):
        self._viewer._restore_local_unit_selection()
        self._remember_synced_view()

    def refresh_units(self):
        self._viewer._sync_unit_combo()


class WorkspaceSession(Protocol):
    def open_tool(self):
        """Used when the workspace also contributes a command."""
        ...

    def on_workspace_event(self, event: WorkspaceEvent) -> None: ...
    def navigation_units(self, document: WorkspaceDocument) -> Sequence[int] | None: ...
    def toolbar_action(self, document: WorkspaceDocument) -> WorkspaceToolbarAction | None: ...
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
    set_document_group: Callable[[WorkspaceDocument, Sequence[WorkspaceDocument]], WorkspaceGroup | None]
    leave_document_group: Callable[[WorkspaceDocument], None]


class AddonRuntime:
    def __init__(self, application, active_document, refresh_labels):
        self.application = application
        self.store = application.addons
        self.active_document = active_document
        self.refresh_labels = refresh_labels
        self.basic_sync = BasicWindowSync(application.workspace_documents)
        self.shortcuts: dict[str, str] = {}
        self.has_navigation_actions = False
        self._sessions: dict[str, tuple[Addon, WorkspaceSession]] = {}
        self._typed_events = False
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
        activated = []
        for item in installed.values():
            if item.compatible and "workspace" in item.contributes and item.id not in self._sessions:
                try:
                    session = self.store.load_module(item).activate_workspace(self._host(item))
                    if item.id == "window_sync":
                        # Drop the global unit union before the add-on attaches to tab groups.
                        self.basic_sync.close()
                    self._sessions[item.id] = (item, session)
                    if item.api_version >= 4:
                        activated.append((item, session))
                except Exception:
                    logging.getLogger(__name__).exception("Cannot activate workspace add-on %s", item.id)

        commands = [item for item, _ in self._sessions.values() if "command" in item.contributes]
        typed_events = any(item.api_version >= 7 for item, _ in self._sessions.values())
        if typed_events != self._typed_events:
            self._typed_events = typed_events
            for document in self.application.workspace_documents():
                document._event_baseline = document.capture() if typed_events else None
        self.has_navigation_actions = any(item.api_version >= 4 for item in commands)
        keys = Counter(item.shortcut_key for item in commands)
        self.shortcuts = {item.shortcut_key: item.id for item in commands
                          if item.shortcut_key is not None and keys[item.shortcut_key] == 1}
        for item, session in activated:
            try:
                # Its routing hooks are registered before attaching to already-open groups.
                self._dispatch(item, session, WorkspaceEvent(WorkspaceEventKind.GROUPS_CHANGED, None))
            except Exception:
                logging.getLogger(__name__).exception("Cannot initialize document groups for %s", item.id)

    def _workspace_hooks(self):
        if self._providers is None:
            self.refresh_providers()
        return self._sessions.values()

    @property
    def basic_sync_available(self) -> bool:
        if self._providers is None:
            self.refresh_providers()
        return "window_sync" not in self._sessions

    @staticmethod
    def _dispatch(item, session, event: WorkspaceEvent):
        if item.api_version >= 7:
            session.on_workspace_event(event)
        else:
            session.event(event.kind.value, event.document, event.settings)

    def event(self, kind: WorkspaceEventKind, document: WorkspaceDocument | None, settings=None, *,
              changed_fields: frozenset[str] = frozenset()):
        kind = WorkspaceEventKind(kind)
        sessions = tuple(self._workspace_hooks())
        state = None
        if self._typed_events and document is not None and kind in (WorkspaceEventKind.READY, WorkspaceEventKind.CHANGED):
            previous = document._event_baseline
            state = document.capture()
            if kind == WorkspaceEventKind.CHANGED:
                changed_fields = (state.local_changed_fields(previous) if previous is not None
                                  else PAIR_SYNC_ALL_FIELDS | {"sync_fields"})
            document._event_baseline = state
        event = WorkspaceEvent(kind, document, changed_fields, state, settings)
        self.basic_sync.on_workspace_event(event)
        for item, session in sessions:
            try:
                self._dispatch(item, session, event)
            except Exception:
                logging.getLogger(__name__).exception("Cannot dispatch %s to %s", kind, item.id)

    def navigation_units(self, document: WorkspaceDocument):
        fields = self.application.root._rfm_settings.sync_fields
        if self.basic_sync.enabled and "unit" in fields:
            units = self.basic_sync.navigation_units(document)
            if units is not None:
                return units
        for item, session in self._workspace_hooks():
            if item.id == "window_sync" and "unit" not in fields:
                continue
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
            self.application.set_document_group, self.application.leave_document_group,
        )

    def output_providers(self) -> tuple[Addon, ...]:
        return tuple(sorted((item for item in self.store.installed().values()
                             if item.compatible and item.output_enabled and "output_workspace" in item.contributes),
                            key=lambda item: item.name.casefold()))

    def open_output(self, provider: Addon, request):
        current = self.store.installed().get(provider.id)
        if current != provider or not provider.compatible or not provider.output_enabled or "output_workspace" not in provider.contributes:
            raise ValueError("This output workspace changed. Choose Export Figures again.")
        return self.store.load_module(provider).open_output(request)

    def open_command(self, key: str, *, workspace_action: bool = False):
        if workspace_action:
            # Installed toolbar and keyboard commands already have a live workspace session.
            return self._sessions[key][1].open_tool()
        item = self.store.installed().get(key)
        if item is None:
            raise ValueError("Install this add-on in Utilities → Add-ons first.")
        if not item.compatible:
            raise ValueError(item.compatibility_message)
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
