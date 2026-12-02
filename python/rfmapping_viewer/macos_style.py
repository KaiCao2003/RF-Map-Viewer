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


class WorkspaceStyles:
    """Widget roles and matching canvas colors for document chrome and dialogs."""

    surface = "RFWorkspace.TFrame"
    toolbar = "RFWorkspaceToolbar.TFrame"
    label = "RFWorkspace.TLabel"
    heading = "RFWorkspaceHeading.TLabel"
    caption = "RFWorkspaceCaption.TLabel"
    toolbar_label = "RFWorkspaceToolbar.TLabel"
    button = "RFWorkspace.TButton"
    action = "RFWorkspacePrimary.TButton"
    toolbutton = "RFWorkspaceTool.TButton"
    metric_button = "Metric.RFWorkspaceTool.TButton"
    tree = "RFWorkspace.Treeview"
    entry = "RFWorkspace.TEntry"
    input_frame = "RFWorkspaceInput.TFrame"
    combo = "RFWorkspace.TCombobox"
    spin = "RFWorkspace.TSpinbox"
    popup = "RFWorkspace.TMenubutton"
    check = "RFWorkspace.TCheckbutton"

    def __init__(self, dark):
        self.background = "#25282e" if dark else "#f8f9fb"
        self.field = "#30343c" if dark else "#ffffff"
        self.tab_strip = "#303238" if dark else "#e3e7ee"
        self.hover = "#3a3d43" if dark else "#f1f3f7"
        self.button_hover = "#484b52" if dark else "#d4dae3"
        self.foreground = "#edf0f5" if dark else "#20242c"
        self.secondary = "#bbc1cb" if dark else "#576170"
        self.accent = "#a5c7ff" if dark else "#245fb8"
        self.line = "#515760" if dark else "#d6dae1"


def configure_workspace_styles(widget) -> WorkspaceStyles:
    """Install a small, interpreter-owned set of controls for shared workspace UI."""
    from PIL import Image, ImageDraw, ImageTk

    style = ttk.Style(widget)
    root = widget._root()
    theme = style.theme_use()
    cache = getattr(root, "_rfm_workspace_styles", {})
    if theme in cache:
        return cache[theme][0]
    aqua = widget.tk.call("tk", "windowingsystem") == "aqua"
    dark = aqua and sum(widget.winfo_rgb("systemWindowBackgroundColor")) < 3 * 32768
    colors = WorkspaceStyles(dark)
    family = widget.tk.call("font", "actual", "TkDefaultFont", "-family")
    hover = "#404650" if dark else "#e7ecf2"
    pressed = "#4e5562" if dark else "#d5dee9"
    primary = "#4478c5" if dark else colors.accent
    muted = "#828996" if dark else "#808997"
    photos = []

    # Nine-slice faces keep native ttk behavior and remain rounded at any button width.
    def face(fill, outline):
        image = Image.new("RGBA", (80, 80))
        if fill or outline:
            ImageDraw.Draw(image).rounded_rectangle((1, 1, 78, 78), radius=21, fill=fill, outline=outline, width=4)
        photo = ImageTk.PhotoImage(image.resize((20, 20), Image.Resampling.LANCZOS), master=root)
        photos.append(photo)
        return photo

    style.element_create("RFWorkspace.fill", "from", "default", "border")
    for role, bg in ((colors.surface, colors.background), (colors.toolbar, colors.field)):
        style.layout(role, [("RFWorkspace.fill", {"sticky": "nswe"})])
        style.configure(role, background=bg, borderwidth=0, relief="flat")
    for role, bg, fg, font in (
        (colors.label, colors.background, colors.foreground, (family, -13)),
        (colors.heading, colors.background, colors.foreground, (family, -17, "bold")),
        (colors.caption, colors.background, colors.secondary, (family, -12)),
        (colors.toolbar_label, colors.field, colors.foreground, (family, -13, "bold")),
    ):
        style.layout(role, [("RFWorkspace.fill", {"sticky": "nswe", "children": [
            ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})
        ]})])
        style.configure(role, background=bg, foreground=fg, font=font, relief="flat", borderwidth=0)

    for role, element, bg, edge, over, down, fg, padding in (
        (colors.button, "RFButton.face", colors.field, colors.line, hover, pressed, colors.foreground, (12, 5)),
        (colors.action, "RFAction.face", primary, primary, "#2158a6", "#1b4686", "white", (12, 5)),
        (colors.toolbutton, "RFTool.face", None, None, hover, pressed, colors.foreground, (7, 4)),
    ):
        style.element_create(element, "image", face(bg, edge),
                             ("disabled", face(colors.background, colors.line if edge else None)),
                             ("pressed", face(down, down)), ("focus", face(bg, colors.accent)),
                             ("active", face(over, over)), border=6, padding=0, sticky="nswe")
        style.layout(role, [(element, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})
        ]})])
        style.configure(role, padding=padding, foreground=fg,
                        background=colors.field if role == colors.toolbutton else colors.background,
                        font=(family, -13), anchor="center", width=-1)
        style.map(role, foreground=[("disabled", muted), ("!disabled", fg)])

    style.configure(colors.metric_button, background=colors.background)
    style.element_create("RFInput.field", "image", face(colors.field, colors.line),
                         ("disabled", face(colors.background, colors.line)),
                         ("focus", face(colors.field, colors.accent)), border=6, sticky="nswe")
    style.layout(colors.input_frame, [("RFInput.field", {"sticky": "nswe"})])
    for name in ("Combobox.downarrow", "Spinbox.uparrow", "Spinbox.downarrow"):
        style.element_create("RF" + name, "from", "clam", name)
    for role, kind in ((colors.entry, "Entry"), (colors.combo, "Combobox"), (colors.spin, "Spinbox")):
        contents = []
        if kind == "Combobox":
            contents.append(("RFCombobox.downarrow", {"side": "right", "sticky": "ns"}))
        elif kind == "Spinbox":
            contents.append(("Spinbox.arrows", {"side": "right", "children": [
                ("RFSpinbox.uparrow", {"side": "top"}), ("RFSpinbox.downarrow", {"side": "bottom"})]}))
        contents.append((f"{kind}.padding", {"sticky": "nswe", "children": [
            (f"{kind}.textarea", {"sticky": "nswe"})]}))
        style.layout(role, [("RFInput.field", {"sticky": "nswe", "children": contents})])
        style.configure(role, font=(family, -13), foreground=colors.foreground, fieldbackground=colors.field,
                        background=colors.field, arrowcolor=colors.secondary, bordercolor=colors.field,
                        lightcolor=colors.field, darkcolor=colors.field, arrowsize=10, padding=(2, 1))
        style.map(role, foreground=[("disabled", muted), ("!disabled", colors.foreground)],
                  fieldbackground=[("readonly", colors.field)])

    style.configure(colors.check, background=colors.background, foreground=colors.foreground, font=(family, -13))
    style.map(colors.check, background=[("active", colors.background)], foreground=[("disabled", muted)])
    if not aqua:
        # Native Aqua supplies its own checkbox and segmented selector. Some
        # X11 themes otherwise use a recessed X indicator and brown raised tabs.
        def checkbox(selected, disabled=False):
            image = Image.new("RGBA", (80, 80))
            draw = ImageDraw.Draw(image)
            color = muted if disabled else primary
            draw.rounded_rectangle((8, 8, 72, 72), radius=13, fill=color if selected else colors.field,
                                   outline=color if selected else colors.secondary, width=4)
            if selected:
                draw.line([(22, 40), (35, 53), (59, 29)], fill="white", width=6)
            photo = ImageTk.PhotoImage(image.resize((17, 17), Image.Resampling.LANCZOS), master=root)
            photos.append(photo)
            return photo

        style.element_create("RFCheck.indicator", "image", checkbox(False),
                             ("disabled", "selected", checkbox(True, True)),
                             ("selected", checkbox(True)), sticky="w")
        style.layout(colors.check, [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("RFCheck.indicator", {"side": "left"}),
            ("Checkbutton.focus", {"side": "left", "children": [("Checkbutton.label", {"sticky": "w"})]})
        ]})])
        segment = "RFWorkspace.TNotebook.Tab"
        style.element_create("RFSegment.face", "image", face(colors.background, None),
                             ("selected", face(colors.field, colors.line)), ("active", face(hover, None)),
                             border=6, padding=0, sticky="nswe")
        style.layout(segment, [("RFSegment.face", {"sticky": "nswe", "children": [
            ("Notebook.padding", {"sticky": "nswe", "children": [
                ("Notebook.focus", {"sticky": "nswe", "children": [("Notebook.label", {"sticky": "nswe"})]})
            ]})
        ]})])
        style.configure(segment, padding=(10, 5), font=(family, -13), foreground=colors.secondary)
        style.map(segment, foreground=[("selected", colors.accent)],
                  expand=[("selected", (0, 0, 0, 0)), ("!selected", (0, 0, 0, 0))])

    style.layout(colors.popup, [("RFInput.field", {"sticky": "nswe", "children": [
        ("RFCombobox.downarrow", {"side": "right", "sticky": "ns"}),
        ("Menubutton.padding", {"sticky": "nswe", "children": [("Menubutton.label", {"sticky": "w"})]})
    ]})])
    style.configure(colors.popup, font=(family, -13), foreground=colors.foreground, background=colors.field,
                    arrowcolor=colors.secondary, lightcolor=colors.field, darkcolor=colors.field,
                    bordercolor=colors.field, arrowsize=10, padding=(2, 1))

    style.element_create("RFTable.field", "from", "clam", "Treeview.field")
    style.layout(colors.tree, [("RFTable.field", {"sticky": "nswe", "children": [
        ("Treeview.padding", {"sticky": "nswe", "children": [("Treeview.treearea", {"sticky": "nswe"})]})
    ]})])
    style.configure(colors.tree, background=colors.field, fieldbackground=colors.field, foreground=colors.foreground,
                    bordercolor=colors.line, lightcolor=colors.field, darkcolor=colors.field,
                    relief="flat", borderwidth=1, rowheight=30, font=(family, -13))
    style.map(colors.tree, background=[("selected", primary)], foreground=[("selected", "#ffffff")])
    heading_style = colors.tree + ".Heading"
    style.layout(heading_style, [("RFWorkspace.fill", {"sticky": "nswe", "children": [
        ("Treeheading.padding", {"sticky": "nswe", "children": [("Treeheading.text", {"sticky": "w"})]})
    ]})])
    style.configure(heading_style, background=colors.background, foreground=colors.secondary,
                    borderwidth=0, relief="flat", font=(family, -12, "bold"), padding=(6, 6))
    # Unstyled controls created by tools and add-ons inherit the same controls
    # as the document workspace. Named roles can still override local details.
    defaults = {
        "TButton": colors.button, "TEntry": colors.entry, "TCombobox": colors.combo,
        "TSpinbox": colors.spin, "TMenubutton": colors.popup, "Treeview": colors.tree,
        "Treeview.Heading": heading_style,
    }
    if not aqua:
        defaults.update({"TCheckbutton": colors.check, "TNotebook.Tab": segment})
    for base, role in defaults.items():
        style.layout(base, style.layout(role))
        style.configure(base, **(style.configure(role) or {}))
        style.map(base, **style.map(role))
    cache[theme] = (colors, photos)
    root._rfm_workspace_styles = cache
    return colors
