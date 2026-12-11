"""Connect the installed Detect RF tool to its owning native document window."""

import json
from pathlib import Path


class NativeDetectionWindow:
    def __init__(self, viewer, directory: Path):
        self.viewer = viewer
        self.directory = directory
        self.selection = None
        self.window = None

    def open(self):
        app = self.viewer._app_root._rfm_application
        self.viewer.withdraw()
        self.viewer.native_detection = self
        self.read_selection()
        self.window = app.open_addon("detect_rf")
        if self.window is None:
            app.quit()
            return
        self.window.transient("")
        self.window.deiconify()
        self.window.bind("<Destroy>", lambda event: app.root.after_idle(app.quit)
                         if event.widget is self.window else None, add="+")
        self.poll()

    def read_selection(self):
        selection = json.loads((self.directory / "selection.json").read_text(encoding="utf-8"))
        if selection != self.selection:
            self.selection = selection
            self.viewer.rf_subtract_var.set(selection["subtraction"])
            self.viewer.range_start_ms_var.set(str(selection["startMS"]))
            self.viewer.range_end_ms_var.set(str(selection["endMS"]))
            unit = selection.get("unitID")
            self.viewer._set_workspace_unit(unit if unit is not None else -1, unavailable=unit is None)
            if self.window is not None:
                self.window.refresh_context()

    def poll(self):
        try:
            self.read_selection()
        except FileNotFoundError:
            self.viewer._app_root._rfm_application.quit()
            return
        self.window.after(150, self.poll)

    def publish(self, selection=None, flags=None, centers=None):
        cells = []
        if selection is not None:
            rows, columns = flags.nonzero()
            center_set = {tuple(cell) for cell in centers}
            cells = [{"y": int(y), "x": int(x), "overlap": bool(flags[y, x] == 2),
                      "center": (y, x) in center_set} for y, x in zip(rows, columns)]
        payload = {"revision": self.selection["revision"], "unitID": selection.unit_id if selection else None,
                   "rangeSeconds": list(selection.time_range_s) if selection else [], "cells": cells}
        try:
            temp = self.directory / "preview.tmp"
            temp.write_text(json.dumps(payload), encoding="utf-8")
            temp.replace(self.directory / "preview.json")
        except FileNotFoundError:
            pass  # The owning document closed during an outstanding computation.
