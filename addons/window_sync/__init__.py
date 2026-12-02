"""Synchronize selected documents in independent, session-local groups."""

from dataclasses import dataclass, field, replace

from .picker import SyncGroupPicker


@dataclass(eq=False)
class SyncGroup:
    number: int
    state: object
    # Each document may clamp the shared state to its own time range or grid.
    baselines: dict = field(default_factory=dict)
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
        self.membership = {}
        self.next_number = 1
        self.picker = None

    def group_for(self, doc):
        return self.membership.get(doc)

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
        if group is None:
            return "Sync…", enabled, ""
        first, *others = group.baselines
        warnings = []
        if any(peer.unit_ids != first.unit_ids for peer in others):
            warnings.append("Unit lists differ · Missing units: N/A")
        if any(peer.grid_axes != first.grid_axes for peer in others):
            warnings.append("Cell selection uses source indices; spatial coordinates differ")
        return f"Sync group {group.number}…", enabled, "\n".join(warnings)

    def navigation_units(self, doc):
        group = self.group_for(doc)
        return _visible_units(group) if group is not None else None

    def set_partners(self, owner, selected):
        ready = self.host.workspace_documents()
        if owner not in ready:
            return
        peers = [doc for doc in ready if doc is not owner and doc in selected]
        if not peers:
            return
        group = self.group_for(owner)
        if group is None:
            state = owner.capture()
            group = SyncGroup(self.next_number, state, {owner: state})
            self.next_number += 1
            self.membership[owner] = group

        for doc in list(group.baselines):
            if doc is not owner and doc not in peers:
                del group.baselines[doc]
                del self.membership[doc]
                doc.restore_selection()

        joining = [doc for doc in peers if doc not in group.baselines]
        losing_members = set()
        for doc in joining:
            old = self.group_for(doc)
            if old is not None:
                del old.baselines[doc]
                losing_members.add(old)
            group.baselines[doc] = None
            self.membership[doc] = group
        for old in losing_members:
            self._reconcile(old)
        self._reconcile(group, joining)
        self.host.refresh_workspace_controls()

    def leave(self, doc, *, closed=False):
        group = self.group_for(doc)
        if group is not None:
            del group.baselines[doc]
            del self.membership[doc]
            if not closed:
                doc.restore_selection()
            self._reconcile(group)
        if not closed:
            self.host.refresh_workspace_controls()

    def _reconcile(self, group, joining=()):
        if len(group.baselines) < 2:
            for doc in group.baselines:
                del self.membership[doc]
                doc.restore_selection()
            return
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

    def _publish(self, group, source):
        state = source.capture()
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

    def event(self, event, doc, value=None):
        if event == "units_changed" and doc is None:
            for group in set(self.membership.values()):
                if not group.broadcasting:
                    self._reconcile(group)
            self.host.refresh_workspace_controls()
            return
        group = self.group_for(doc)
        if event == "closed":
            self.leave(doc, closed=True)
            if self.picker is not None:
                ready = self.host.workspace_documents()
                if self.picker.owner is doc or len(ready) < 2:
                    self.picker.destroy()
                else:
                    self.picker.refresh_documents(ready)
        elif event == "ready":
            if group is not None:
                self._reconcile(group, (doc,))
            if self.picker is not None:
                self.picker.refresh_documents(self.host.workspace_documents())
        elif group is not None and not group.broadcasting:
            if event == "changed":
                self._publish(group, doc)
            elif event == "units_changed":
                self._reconcile(group)
            elif event == "settings":
                self._settings_changed(group, doc, value)

    def close(self):
        if self.picker is not None:
            self.picker.destroy()
        members, self.membership = self.membership, {}
        for doc in members:
            doc.restore_selection()


def activate_workspace(host):
    return WindowSync(host)
