"""Keyboard and native button presentation shared by the downloadable utilities."""

try:
    from rfmapping_viewer.macos_style import symbol_options
except ImportError:
    # The 1.11.19 viewer predates SF Symbol support; keep each action's text.
    def symbol_options(window, name, height=14):
        return {}


try:
    from .keyboard import bind_action
except ModuleNotFoundError:  # The release builder puts the host's keyboard module inside each ZIP.
    from rfmapping_viewer.keyboard import bind_action


def heading_font(window):
    if window.tk.call("tk", "windowingsystem") == "aqua":
        family = window.tk.call("font", "actual", "TkDefaultFont", "-family")
        return family, -15, "bold"
    return "TkHeadingFont"
