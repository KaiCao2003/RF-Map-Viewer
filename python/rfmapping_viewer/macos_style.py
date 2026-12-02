"""Aqua window surfaces, text roles and system symbols for viewer tools."""

from rfmapping_viewer.tk_support import ttk


def apply_macos_window_style(window) -> bool:
    if window.tk.call("tk", "windowingsystem") != "aqua":
        return False
    style = ttk.Style(window)
    window.configure(background="systemWindowBackgroundColor")
    for role, background in (("MacWindow", "systemWindowBackgroundColor"), ("MacSurface", "systemTextBackgroundColor")):
        style.configure(f"{role}.TFrame", background=background)
        style.configure(f"{role}.TLabel", background=background, foreground="systemLabelColor", font="TkDefaultFont")
        style.configure(f"{role}.TCheckbutton", background=background, foreground="systemLabelColor", font="TkDefaultFont")
    family = window.tk.call("font", "actual", "TkDefaultFont", "-family")
    style.configure("MacHeading.TLabel", background="systemTextBackgroundColor", foreground="systemLabelColor",
                    font=(family, -15, "bold"))
    style.configure("MacCaption.TLabel", background="systemTextBackgroundColor", foreground="systemSecondaryLabelColor",
                    font="TkSmallCaptionFont")
    style.configure("MacWindow.TNotebook", background="systemWindowBackgroundColor", borderwidth=0)
    style.configure("MacWindow.TNotebook.Tab", padding=(9, 4), font="TkDefaultFont")
    return True


def symbol_options(window, name, height=14, *, compound="left"):
    """Keep one SF Symbol image per size and interpreter for labels, tabs and buttons."""
    if window.tk.call("tk", "windowingsystem") != "aqua":
        return {}
    from rfmapping_viewer.macos_symbols import system_symbol

    root = window._root()
    if not hasattr(root, "_rfm_control_symbols"):
        root._rfm_control_symbols = {}
    key = (name, height)
    if key not in root._rfm_control_symbols:
        root._rfm_control_symbols[key] = system_symbol(root, name, height)
    return {"image": root._rfm_control_symbols[key], "compound": compound}
