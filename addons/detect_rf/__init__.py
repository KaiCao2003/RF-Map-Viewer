"""Document-scoped Detect RF command."""


class DetectionSession:
    def __init__(self, host):
        self.host = host
        self.windows = {}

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

    def event(self, event, doc, value=None):
        window = self.windows.get(doc)
        if window is not None:
            if event == "closed":
                window.destroy()
            elif event in ("ready", "changed", "units_changed", "settings"):
                window.refresh_context()

    def navigation_units(self, doc):
        return None

    def toolbar_action(self, doc):
        return None

    def close(self):
        for window in tuple(self.windows.values()):
            window.destroy()
        self.windows.clear()


def activate_workspace(host):
    return DetectionSession(host)
