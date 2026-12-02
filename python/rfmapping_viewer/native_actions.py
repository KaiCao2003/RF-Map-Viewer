"""Deliver AppKit actions on Tk's own event loop."""

from collections import deque


class TkActionQueue:
    """AppKit can run inside Tcl_DoOneEvent while _tkinter has released the GIL.

    A Cocoa callback may enqueue an action, but even calling Tk's after() from
    that callback reenters Tcl. Only the timer installed by Tk touches widgets.
    """

    def __init__(self, window):
        self.window = window
        self.pending = deque()
        self.timer = window.after(40, self._drain)

    def submit(self, action, *args):
        if self.timer is not None:
            self.pending.append((action, args))

    def _drain(self):
        self.timer = self.window.after(40, self._drain)
        while self.pending:
            action, args = self.pending.popleft()
            action(*args)

    def close(self):
        if self.timer is not None:
            self.window.after_cancel(self.timer)
            self.timer = None
        self.pending.clear()
