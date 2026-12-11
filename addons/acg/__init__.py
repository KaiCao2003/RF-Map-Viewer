"""Open a recording's ACG directly or follow the selected unit of an RF map."""

from rfmapping_viewer.addon_api import WorkspaceEvent, WorkspaceEventKind as EventKind

from .window import AutocorrelogramWindow


class Autocorrelograms:
    def __init__(self, host):
        self.host = host
        self.windows = {}
        self._refresh_after = None

    def _probe(self, doc):
        context = doc.recording_context()
        return context.probe_name if context is not None else None

    def open_tool(self):
        doc = self.host.active_workspace_document()
        window = self.windows.get(doc)
        if window is None:
            window = AutocorrelogramWindow(self.host.root, doc)
            self.windows[doc] = window

            def forget(event):
                if event.widget is window:
                    self.windows.pop(doc, None)

            window.bind("<Destroy>", forget, add="+")
        if doc is None:
            window.refresh()
        else:
            window.set_source(self._probe(doc))
        window.deiconify()
        window.lift()
        window.focus_set()
        return window

    def on_workspace_event(self, event: WorkspaceEvent):
        doc = event.document
        if event.kind == EventKind.CHANGED and not event.changed_fields.intersection({"unit", "rf_range", "sync_fields"}):
            return
        if not any(source is not None for source in self.windows):
            return
        if event.kind == EventKind.CLOSED and doc is not None and doc in self.windows:
            self.windows[doc].destroy()
        elif event.kind == EventKind.READY and doc is not None and doc in self.windows:
            self.windows[doc].set_source(self._probe(doc), force=True)
        # Sync can update other open views later in the same host callback.
        if self.windows and self._refresh_after is None:
            self._refresh_after = self.host.root.after_idle(self._refresh)

    def _refresh(self):
        self._refresh_after = None
        for doc, window in self.windows.items():
            if doc is not None:
                window.refresh()

    def navigation_units(self, doc):
        return None

    def toolbar_action(self, doc):
        return None

    def close(self):
        if self._refresh_after is not None:
            self.host.root.after_cancel(self._refresh_after)
            self._refresh_after = None
        for window in tuple(self.windows.values()):
            window.destroy()


def activate_workspace(host):
    return Autocorrelograms(host)
