"""Open a recording's ACG directly or follow the selected unit of an RF map."""

from rfmapping_viewer.companions import probe_name_for_rf

from .window import AutocorrelogramWindow


class Autocorrelograms:
    def __init__(self, host):
        self.host = host
        self.windows = {}
        self._refresh_after = None

    def _probe(self, doc):
        if doc is self.host.active_workspace_document():
            snapshot = self.host.active_document()
            if snapshot is not None and snapshot.probe_name:
                return snapshot.probe_name
        value = doc.metadata_value("probe")
        if value is None:
            value = doc.metadata_value("probeNumber")
        return value if value is not None else probe_name_for_rf(doc.path)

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

    def event(self, event, doc, value=None):
        if not any(source is not None for source in self.windows):
            return
        if event == "closed" and doc is not None and doc in self.windows:
            self.windows[doc].destroy()
        elif event == "ready" and doc is not None and doc in self.windows:
            self.windows[doc].set_source(self._probe(doc), force=True)
        if event in ("ready", "closed", "changed", "units_changed", "settings", "groups_changed"):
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
