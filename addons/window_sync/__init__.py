"""Synchronize views that share a named viewer tab group."""

from dataclasses import dataclass, replace

from rfmapping_viewer.addon_api import WorkspaceEvent, WorkspaceEventKind as EventKind, WorkspaceToolbarAction

from .picker import SyncGroupPicker


@dataclass(eq=False)
class GroupState:
    state: object
    # Each document may clamp the shared state to its own time range or grid.
    baselines: dict
    broadcasting: bool = False


def _visible_units(group):
    return sorted({unit for doc in group.baselines for unit in doc.visible_unit_ids})


def _next_visible_unit(units, selected):
    if not units or selected in units:
        return selected
    return next((unit for unit in units if unit > selected), units[0])


class WindowSync:
    def __init__(self, host):
        self.host = host
        self.states = {}
        self._group_source = None
        self.picker = None

    def group_for(self, doc):
        state = self.states.get(doc.tab_group)
        return state if state is not None and doc in state.baselines else None

    def open_tool(self):
        if self.picker is not None:
            self.picker.lift()
            self.picker.focus_set()
            return self.picker
        owner = self.host.active_workspace_document()
        documents = self.host.workspace_documents()
        if owner is None or len(documents) < 2:
            from tkinter import messagebox
            messagebox.showinfo("Window Sync", "Open at least two RF documents to create a sync group.",
                                parent=self.host.root)
            return None
        self.picker = SyncGroupPicker(self, owner, documents)
        return self.picker

    def toolbar_action(self, doc):
        group = self.group_for(doc)
        enabled = len(self.host.workspace_documents()) >= 2
        title = f"Sync · {doc.tab_group.name}…" if doc.tab_group is not None else "Sync…"
        if group is None:
            return WorkspaceToolbarAction(title, enabled)
        first, *others = group.baselines
        warnings = []
        if any(peer.unit_ids != first.unit_ids for peer in others):
            warnings.append("Unit lists differ · Missing units: N/A")
        if any(peer.grid_axes != first.grid_axes for peer in others):
            warnings.append("Cell selection uses source indices; spatial coordinates differ")
        return WorkspaceToolbarAction(title, enabled, "\n".join(warnings))

    def navigation_units(self, doc):
        group = self.group_for(doc)
        return _visible_units(group) if group is not None else None

    def set_partners(self, owner, selected):
        self._group_source = owner
        try:
            self.host.set_document_group(owner, selected)
        finally:
            self._group_source = None

    def leave(self, doc):
        self.host.leave_document_group(doc)

    def _update_groups(self, documents, reloaded=None):
        # Only the host owns membership. Cache view baselines while at least two members are open.
        rosters = {}
        for doc in documents:
            if doc.tab_group is not None:
                rosters.setdefault(doc.tab_group, []).append(doc)

        previous = {doc for state in self.states.values() for doc in state.baselines}
        active = {}
        changes = []
        for key, members in rosters.items():
            if len(members) < 2:
                continue
            state = self.states.get(key)
            if state is None:
                source = self._group_source or self.host.active_workspace_document()
                if source not in members:
                    source = members[0]
                baseline = source.capture()
                state = GroupState(baseline, {source: baseline})
            joining = [doc for doc in members if doc not in state.baselines or doc is reloaded]
            if joining or len(members) != len(state.baselines):
                state.baselines = {doc: state.baselines.get(doc) for doc in members}
                changes.append((state, joining))
            active[key] = state

        self.states = active
        paired = {doc for state in active.values() for doc in state.baselines}
        for doc in previous.difference(paired).intersection(documents):
            doc.restore_selection()
        for state, joining in changes:
            self._reconcile(state, joining)

    def _reconcile(self, group, joining=()):
        units = _visible_units(group)
        unit = _next_visible_unit(units, group.state.unit_id)
        changed = unit != group.state.unit_id
        if changed:
            group.state = replace(group.state, unit_id=unit)
        group.broadcasting = True
        try:
            for doc in group.baselines:
                if doc in joining:
                    doc.apply(group.state)
                elif changed:
                    doc.apply(group.state, frozenset({"unit"}))
                if not units:
                    doc.select_unit(unit, unavailable=True)
                doc.refresh_units()
                if doc in joining or changed or not units:
                    group.baselines[doc] = doc.capture()
        finally:
            group.broadcasting = False

    def _publish(self, group, source, state):
        fields = state.changed_fields(group.baselines[source])
        if not fields:
            return
        group.baselines[source] = state
        group.state = group.state.merging(state, fields)
        group.broadcasting = True
        try:
            for doc, baseline in group.baselines.items():
                if doc is source:
                    continue
                doc.apply(state, fields)
                if fields == {"timeline_scroll"}:
                    # Updating scroll position doesn't require measuring the target's full view.
                    group.baselines[doc] = replace(baseline, timeline_scroll_fraction=state.timeline_scroll_fraction)
                else:
                    group.baselines[doc] = doc.capture()
        finally:
            group.broadcasting = False

    def _settings_changed(self, group, source, settings):
        group.broadcasting = True
        try:
            for doc in group.baselines:
                if doc is not source:
                    doc.apply_settings(settings)
            # Different filters can change each file's visible units.
            units = _visible_units(group)
            unit = _next_visible_unit(units, source.capture().unit_id)
            for doc in group.baselines:
                doc.select_unit(unit, unavailable=not units)
                group.baselines[doc] = doc.capture()
            group.state = group.baselines[source]
        finally:
            group.broadcasting = False

    def on_workspace_event(self, event: WorkspaceEvent):
        doc = event.document
        if event.kind in (EventKind.GROUPS_CHANGED, EventKind.CLOSED, EventKind.READY):
            ready = self.host.workspace_documents()
            self._update_groups(ready, reloaded=doc if event.kind == EventKind.READY else None)
            if self.picker is not None:
                if self.picker.owner not in ready or len(ready) < 2:
                    self.picker.destroy()
                else:
                    self.picker.refresh_documents(ready)
            return
        if event.kind == EventKind.UNITS_CHANGED and event.scope == "workspace":
            for group in self.states.values():
                if not group.broadcasting:
                    self._reconcile(group)
            self.host.refresh_workspace_controls()
            return
        group = self.group_for(doc)
        if group is not None and not group.broadcasting:
            if event.kind == EventKind.CHANGED:
                self._publish(group, doc, event.state or doc.capture())
            elif event.kind == EventKind.UNITS_CHANGED:
                self._reconcile(group)
            elif event.kind == EventKind.SETTINGS:
                self._settings_changed(group, doc, event.settings)

    def close(self):
        if self.picker is not None:
            self.picker.destroy()
        states, self.states = self.states, {}
        for state in states.values():
            for doc in state.baselines:
                doc.restore_selection()


def activate_workspace(host):
    return WindowSync(host)
