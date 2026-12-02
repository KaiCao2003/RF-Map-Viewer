"""Bind desktop command keys to the same action as the corresponding control."""

_EDITING_CLASSES = {"Entry", "TEntry", "TCombobox", "Text", "Spinbox", "TSpinbox"}


def command_modifier_mask(windowing_system):
    # Tk uses the same Mod flags for different native keys. On Windows Mod1 is NumLock;
    # on Aqua it is Command. Never match keyboard locks or the extended-arrow flag.
    if windowing_system == "win32":
        return 0x0004 | 0x0010 | 0x20000
    if windowing_system == "aqua":
        return 0x0004 | 0x0008 | 0x0010 | 0x20000
    return 0x0004 | 0x0008 | 0x0040 | 0x0080 | 0x20000


def bind_action(window, shortcut, action, *, widget=None, preserve_editing=False):
    system = window.tk.call("tk", "windowingsystem")
    modifier = "Command" if system == "aqua" else "Control"
    primary_bit = 0x0008 if system == "aqua" else 0x0004
    other_modifiers = (command_modifier_mask(system) & ~primary_bit) | 0x0001
    target = window if widget is None else widget

    def invoke(event):
        if event.state & other_modifiers:
            return None
        if preserve_editing and event.widget.winfo_class() in _EDITING_CLASSES:
            return None
        action()
        return "break"

    # Caps Lock changes letter keysyms on both desktop platforms.
    keys = (shortcut.lower(), shortcut.upper()) if len(shortcut) == 1 and shortcut.isalpha() else (shortcut,)
    for key in keys:
        target.bind(f"<{modifier}-{key}>", invoke)
