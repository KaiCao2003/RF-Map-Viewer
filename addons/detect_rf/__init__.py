"""Document-scoped Detect RF command."""

from rfmapping_viewer.addon_api import WorkspaceEvent, WorkspaceEventKind as EventKind


class DetectionSession:
    def __init__(self, host):
        self.host = host
        self.windows = {}
        self._refresh_after = None

    def open_tool(self):
        doc = self.host.active_workspace_document()
        if doc is None:
            raise ValueError("Open an RF map first.")
        window = self.windows.get(doc)
        if window is None:
            try:
                from .window import DetectionWindow
            except ModuleNotFoundError as error:
                if error.name != "RF":
                    raise
                raise ValueError("Detect RF requires the desktop analysis runtime. For a source install, use Python 3.12+ and pip install '.[detect-rf]'.") from error
            window = DetectionWindow(doc)
            self.windows[doc] = window
            window.bind("<Destroy>", lambda event: self.windows.pop(doc, None) if event.widget is window else None, add="+")
        window.refresh_context()
        window.deiconify()
        window.lift()
        window.focus_set()
        return window

    def on_workspace_event(self, event: WorkspaceEvent):
        if event.kind == EventKind.CLOSED:
            if window := self.windows.get(event.document):
                window.destroy()
        if event.kind == EventKind.CHANGED and not event.changed_fields.intersection({"unit", "rf_range", "sync_fields"}):
            return
        # A sync session may apply this edit to another document after our callback.
        if self.windows and self._refresh_after is None:
            self._refresh_after = self.host.root.after_idle(self._refresh_contexts)

    def _refresh_contexts(self):
        self._refresh_after = None
        for window in self.windows.values():
            window.refresh_context()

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
        self.windows.clear()


def activate_workspace(host):
    return DetectionSession(host)
