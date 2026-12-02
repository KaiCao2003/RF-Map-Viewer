"""Theme and text roles for the recording window and its scientific panels."""

from rfmapping_viewer.macos_style import apply_macos_window_style, configure_workspace_styles, symbol_options
from rfmapping_viewer.tk_support import ttk


def configure_document_style(window) -> bool:
    style = ttk.Style(window)
    aqua = window.tk.call("tk", "windowingsystem") == "aqua"
    theme = "aqua" if aqua else "clam"
    if theme in style.theme_names() and style.theme_use() != theme:
        style.theme_use(theme)

    palette = configure_workspace_styles(window)
    chrome = palette.background
    sidebar = chrome if aqua else "#f0f1f4"
    text, secondary = palette.foreground, palette.secondary
    family = window.tk.call("font", "actual", "TkDefaultFont", "-family")
    style.configure("TFrame", background=chrome)
    style.configure("TLabel", background=chrome, foreground=text)
    style.configure("Sidebar.TFrame", background=sidebar)
    style.configure("Sidebar.TLabel", background=sidebar, foreground=text)
    style.configure("SidebarMuted.TLabel", background=sidebar, foreground=secondary)
    style.configure("Sidebar.TCheckbutton", background=sidebar, foreground=text)
    style.configure("Section.TLabel", background=sidebar, foreground=secondary, font=(family, 11, "bold"))
    style.configure("SidebarTitle.TLabel", background=sidebar, foreground=text, font=(family, 12, "bold"))
    style.configure("Toolbar.TFrame", background=chrome)
    style.configure("Status.TLabel", background=chrome, foreground=secondary, font=(family, 10))
    style.configure("TNotebook", background="white", borderwidth=0)
    style.configure("TNotebook.Tab", padding=(14, 7))

    # Charts and annotations share the opaque white surface used by exports.
    style.configure("Panel.TFrame", background="white")
    style.configure("Panel.TLabel", background="white", foreground="#1d1d1f")
    style.configure("Muted.TLabel", background="white", foreground="#616168")
    style.configure("Title.TLabel", background="white", foreground="#1d1d1f", font=(family, 13, "bold"))
    style.configure("Value.TLabel", background="white", foreground="#1d1d1f", font=(family, 11, "bold"))
    for hd_class, background, foreground in (
        (1, "#fff3c4", "#805b00"), (2, "#dff5e8", "#08783f"), (3, "#dcecff", "#185da8"),
    ):
        style.configure(f"HDClass{hd_class}.TLabel", background=background, foreground=foreground,
                        font=(family, 10, "bold"), padding=(6, 2))

    if aqua:
        apply_macos_window_style(window)
        style.configure("Workspace.Toolbar.TLabel", background=chrome, foreground=secondary, font=(family, 11, "bold"))
        style.configure("Workspace.TCheckbutton", background=chrome, foreground=text)
        style.configure("Workspace.TButton", padding=(7, 2))
        style.configure("Workspace.Toolbutton", padding=(4, 2))
        style.configure("Measure.TLabel", background="white", foreground="#505966", font=(family, 11))
        style.configure("PlotTitle.TLabel", background="white", foreground="#222830", font=(family, 12, "bold"))
        style.layout("Workspace.TNotebook", [("Notebook.padding", {"sticky": "nswe"})])
        style.configure("Workspace.TNotebook", background="white", borderwidth=0)
        style.configure("Workspace.TNotebook.Tab", padding=(11, 3))
    return aqua


def document_icons(window):
    symbols = {
        "leading": ("sidebar.leading", 15), "trailing": ("sidebar.trailing", 15),
        "bottom": ("rectangle.split.1x2", 15),
        "previous": ("chevron.left", 13), "next": ("chevron.right", 13),
    }
    return {key: symbol_options(window, name, height).get("image", "") for key, (name, height) in symbols.items()}
