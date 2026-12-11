"""The viewer's single, opt-in synchronization session across all ready documents."""

from dataclasses import replace

from rfmapping_viewer.constants import PAIR_SYNC_ALL_FIELDS
from rfmapping_viewer.workspace_events import WorkspaceEvent, WorkspaceEventKind as EventKind, WorkspaceToolbarAction


class BasicWindowSync:
    def __init__(self, get_documents):
        self._documents = get_documents
        self._state = None
        # A recipient can clamp time, grid and other controls to its own file.
        self._baselines = {}
        self._updating = False
        self._toolbar = None

    @property
    def enabled(self):
        return self._state is not None

    def toolbar_action(self, doc):
        if self._toolbar is None:
            documents = self._documents()
            count = len(documents)
            warnings = []
            if count >= 2:
                first, *others = documents
                if self.enabled:
                    warnings.append(f"{count} documents synced")
                fields = self._state.sync_fields if self.enabled else PAIR_SYNC_ALL_FIELDS
                if "unit" in fields:
                    first_units = first.unit_ids
                    if any(peer.unit_ids != first_units for peer in others):
                        warnings.append("Unit lists differ · Missing units: N/A")
                if self.enabled and "selected_cell" in fields:
                    first_axes = first.grid_axes
                    if any(peer.grid_axes != first_axes for peer in others):
                        warnings.append("Cell selection uses source indices; spatial coordinates differ")
            self._toolbar = WorkspaceToolbarAction(
                "Stop syncing all" if self.enabled else "Sync all windows", count >= 2, " · ".join(warnings),
            )
        return self._toolbar

    def toggle(self, source):
        if self.enabled:
            self.close()
            return
        documents = self._documents()
        if len(documents) >= 2 and source in documents:
            self._state = source.capture()
            self._baselines[source] = self._state
            self.on_workspace_event(WorkspaceEvent(EventKind.READY, None))

    def close(self):
        self._toolbar = None
        previous, self._baselines = self._baselines, {}
        self._state = None
        if previous:
            for doc in self._documents():
                if doc in previous:
                    doc.restore_selection()

    def navigation_units(self, doc):
        if doc in self._baselines:
            return self._visible_ids()
        return None

    def _visible_ids(self):
        return sorted({unit for doc in self._baselines for unit in doc.visible_unit_ids})

    def _reconcile(self, reloaded=None, *, settings_changed=False):
        documents = self._documents()
        if len(documents) < 2:
            self.close()
            return
        previous = self._baselines
        self._baselines = {doc: previous.get(doc) for doc in documents}
        units = self._visible_ids()
        selected = self._state.unit_id
        if units and selected not in units:
            selected = next((unit for unit in units if unit > selected), units[0])
        unit_changed = selected != self._state.unit_id
        if unit_changed:
            self._state = replace(self._state, unit_id=selected)
        for doc in documents:
            joining = doc not in previous or doc is reloaded
            if joining:
                doc.apply(self._state)
            if not units or settings_changed:
                doc.select_unit(selected, unavailable=not units)
            elif unit_changed and not joining:
                doc.apply(self._state, frozenset({"unit"}))
            doc.refresh_units()
            if joining or unit_changed or not units or settings_changed:
                self._baselines[doc] = doc.capture()

    def _publish(self, source, incoming):
        fields = incoming.changed_fields(self._baselines[source])
        if not fields:
            return
        if "sync_fields" in fields:
            self._toolbar = None
        self._state = self._state.merging(incoming, fields)
        self._baselines[source] = incoming
        for doc, baseline in self._baselines.items():
            if doc is source:
                continue
            doc.apply(incoming, fields)
            if fields == {"timeline_scroll"}:
                # Scrolling only changes this fraction and shouldn't measure the entire target view.
                self._baselines[doc] = replace(baseline, timeline_scroll_fraction=incoming.timeline_scroll_fraction)
            else:
                self._baselines[doc] = doc.capture()

    def on_workspace_event(self, event: WorkspaceEvent):
        doc = event.document
        if event.kind in (EventKind.READY, EventKind.CLOSED):
            self._toolbar = None
        if not self.enabled or self._updating:
            return
        self._updating = True
        try:
            if event.kind in (EventKind.READY, EventKind.CLOSED, EventKind.UNITS_CHANGED):
                self._reconcile(doc if event.kind == EventKind.READY else None)
            elif doc in self._baselines:
                if event.kind == EventKind.CHANGED:
                    self._publish(doc, event.state or doc.capture())
                elif event.kind == EventKind.SETTINGS:
                    for peer in self._baselines:
                        if peer is not doc:
                            peer.apply_settings(event.settings)
                    # Resolve the selected cluster after every file has adopted the new filter.
                    self._state = doc.capture()
                    self._reconcile(settings_changed=True)
                    self._state = self._baselines[doc]
        finally:
            self._updating = False
