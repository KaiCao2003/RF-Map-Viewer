"""Bind desktop command keys to the same action as the corresponding control."""

_EDITING_CLASSES = {"Entry", "TEntry", "TCombobox", "Text", "Spinbox", "TSpinbox"}


def bind_action(window, shortcut, action, *, widget=None, preserve_editing=False):
    modifier = "Command" if window.tk.call("tk", "windowingsystem") == "aqua" else "Control"
    target = window if widget is None else widget

    def invoke(event):
        if preserve_editing and event.widget.winfo_class() in _EDITING_CLASSES:
            return None
        action()
        return "break"

    # Caps Lock changes letter keysyms on both desktop platforms.
    keys = (shortcut.lower(), shortcut.upper()) if len(shortcut) == 1 and shortcut.isalpha() else (shortcut,)
    for key in keys:
        target.bind(f"<{modifier}-{key}>", invoke)
