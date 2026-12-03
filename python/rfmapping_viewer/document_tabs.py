"""A native document window with independently owned RF viewer pages."""

from __future__ import annotations

from dataclasses import dataclass, field

from rfmapping_viewer.addon_api import WorkspaceGroup
from rfmapping_viewer.keyboard import command_modifier_mask

from rfmapping_viewer.document_tab_strip import GROUP_COLORS, DocumentTabStrip
from rfmapping_viewer.macos_style import configure_workspace_styles
from rfmapping_viewer.tk_support import set_macos_content_titlebar, tk, ttk


@dataclass(eq=False)
class TabGroup:
    name: str
    color: str
    collapsed: bool = False
    handle: WorkspaceGroup = field(init=False, repr=False)

    def __post_init__(self):
        self.handle = WorkspaceGroup(self)


class DocumentWindow(tk.Toplevel):
    def __init__(self, root):
        super().__init__(root)
        self.withdraw()
        self.pages = []
        self.active = None
        self.membership = root._rfm_application.tab_membership
        self.closing = False
        self._tabs_in_titlebar = False
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.bar = DocumentTabStrip(
            self, select=self.select, close=lambda page: page._close_window(),
            toggle_group=self.toggle_group, context=self._context_menu,
            new_tab=self._new_tab, overflow=self._show_tabs, reorder=self.reorder,
        )
        self.tab_menu = tk.Menu(self.bar, tearoff=False)
        self.group_editor = None
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.bind("<Map>", self._route_page_events)
        self.bind("<FocusIn>", self._focused)
        self._bind_switching()

    def _bind_switching(self):
        modifiers = ["Control"]
        if self.tk.call("tk", "windowingsystem") == "aqua":
            modifiers.append("Command")
        for modifier in modifiers:
            self.bind(f"<{modifier}-t>", self._new_tab)
            for digit in range(1, 10):
                self.bind(f"<{modifier}-Key-{digit}>",
                          lambda event, n=digit: self._switch(index=-1 if n == 9 else n - 1))
            self.bind(f"<{modifier}-Tab>", lambda event: self._switch(delta=1))
            self.bind(f"<{modifier}-Shift-Tab>", lambda event: self._switch(delta=-1))
        system = self.tk.call("tk", "windowingsystem")
        primary = "Command" if system == "aqua" else "Control"
        self.bind(f"<{primary}-KeyPress>", self._addon_shortcut)
        if system == "x11":
            self.bind("<Control-ISO_Left_Tab>", lambda event: self._switch(delta=-1))

    def _addon_shortcut(self, event):
        page = self.active
        application = self.master._rfm_application
        key = application.addon_runtime.shortcuts.get(event.keysym.lower())
        if key is None or page is None or not page._viewer_ready or page._shortcut_uses_editing_widget(event):
            return None
        system = self.tk.call("tk", "windowingsystem")
        primary_bit = 0x0008 if system == "aqua" else 0x0004
        if event.state & ((command_modifier_mask(system) & ~primary_bit) | 0x0001):
            return None
        button = page.addon_toolbar_buttons.get(key)
        if button is None or button.instate(["disabled"]):
            return None
        self.master._rfm_active_viewer = page
        application.open_addon(key, workspace_action=True)
        return "break"

    def _switch(self, *, index=None, delta=0):
        if len(self.pages) < 2:
            return None
        if index is None:
            index = (self.pages.index(self.active) + delta) % len(self.pages)
        if index < len(self.pages):
            self.select(self.pages[index])
        return "break"

    def _route_page_events(self, event):
        widget = event.widget
        if not isinstance(widget, tk.Misc) or widget is self:
            return
        parent = widget
        while parent.master is not self:
            parent = parent.master
            if parent is None:
                return
        page = self.active if parent is self.bar else parent
        if page in self.pages:
            self._set_page_tag(widget, page)

    def _set_page_tag(self, widget, page):
        # A document gets its own toplevel-style key bindings. The window sees
        # Ctrl+Tab before TNotebook, while text fields keep their editing keys.
        page_tag, window_tag = str(page), str(self)
        previous = getattr(widget, "_rfm_document_tag", None)
        tags = [tag for tag in widget.bindtags() if tag not in (page_tag, previous, window_tag)]
        if widget is page:
            tags.insert(0, page_tag)
        else:
            tags.insert(tags.index("all") if "all" in tags else len(tags), page_tag)
        tags.insert(0 if widget is self else 1, window_tag)
        widget.bindtags(tuple(tags))
        widget._rfm_document_tag = page_tag

    def _focused(self, _event):
        if self.active is not None:
            self.active._on_window_focus()

    def add(self, page):
        self.pages.append(page)
        self.select(page, focus=False)

    def select(self, page, *, focus=True):
        group = self.membership.get(page)
        expanding_group = group is not None and group.collapsed
        if expanding_group:
            group.collapsed = False
        previous = self.active
        if previous is not page:
            if previous is not None:
                previous.grid_remove()
            self.active = page
            page.grid(row=1, column=0, sticky="nsew")
        self.master._rfm_active_viewer = page
        if expanding_group:
            self.master._rfm_application.refresh_document_strips()
        else:
            self.refresh()
        if previous is not page and page._viewer_ready and self.master._rfm_application.addon_runtime.has_navigation_actions:
            page._refresh_workspace_controls()
        if focus:
            if page._viewer_ready:
                page._focus_active_canvas()
            else:
                page.focus_set()

    def refresh(self):
        page = self.active
        if page is None or self.closing:
            return
        for widget in (self, self.bar):
            self._set_page_tag(widget, page)
        self.title(page.document_title)
        menu = getattr(page, "_menu", None)
        if menu is not None:
            self.configure(menu=menu)
        if len(self.pages) < 2 and page not in self.membership and not (
            self.master._rfm_settings.open_files_in_tabs and page._viewer_ready
        ):
            self.bar.grid_remove()
            if self._tabs_in_titlebar:
                self.bar.titlebar_window.setMovable_(True)
                self.bar.titlebar_window = None
                set_macos_content_titlebar(self, False)
                self._tabs_in_titlebar = False
            return
        if self.tk.call("tk", "windowingsystem") == "aqua" and not self._tabs_in_titlebar:
            self._tabs_in_titlebar = set_macos_content_titlebar(self, True)
            if self._tabs_in_titlebar:
                from rfmapping_viewer.tk_support import macos_window

                native = macos_window(self)
                # Native titlebar dragging otherwise consumes the first drag after a popover closes.
                native.setMovable_(False)
                native.setMovableByWindowBackground_(False)
                self.bar.titlebar_window = native
                self.bar.left_inset = 85
        self.bar.grid(row=0, column=0, sticky="ew")
        self.bar.render(self.pages, page, self.membership, self._tab_label)

    def _new_tab(self, _event=None):
        self.active._open_json(in_tab=True)
        return "break"

    def toggle_group(self, group):
        group.collapsed = not group.collapsed
        if group.collapsed and self.membership.get(self.active) is group:
            # Prefer the next visible tab. If every tab is folded, the current
            # document stays on screen until another tab is selected.
            index = self.pages.index(self.active)
            for page in self.pages[index + 1:] + self.pages[:index]:
                member = self.membership.get(page)
                if member is None or not member.collapsed:
                    self.select(page)
                    break
        self.master._rfm_application.refresh_document_strips()

    def reorder(self, page, target):
        if page is target:
            return
        index = self.pages.index(target)
        self.pages.remove(page)
        self.pages.insert(index, page)
        group = self.membership.get(target)
        if group:
            self.membership[page] = group
        else:
            self.membership.pop(page, None)
        self.select(page)
        self.master._rfm_application.groups_changed()

    def _tab_label(self, page, *, full=False):
        path = page.document_path
        name = (str(path) if full else path.name) if path else "Welcome"
        if full:
            group = self.membership.get(page)
            parts = [group.name] if group else []
            return " · ".join([*parts, name, *page.file_labels])
        return name

    def _context_menu(self, page, group, x, y):
        if page is None and group is not None:
            member = next(doc for doc in self.pages if self.membership.get(doc) is group)
            self._edit_name(member, new=False, anchor=(x, y))
            return
        self._populate_menu(page)
        self.tab_menu.tk_popup(x, y)

    def _show_tabs(self, x, y):
        self._populate_menu(self.active, show_documents=True)
        self.tab_menu.tk_popup(x, y)

    def _populate_menu(self, page=None, *, show_documents=False):
        menu = self.tab_menu
        menu.delete(0, "end")
        # Tk does not destroy cascade widgets when deleting their menu entries.
        for child in menu.winfo_children():
            child.destroy()
        page = page or self.active
        groups = list(dict.fromkeys(self.membership.values()))
        group = self.membership.get(page)
        menu.add_command(label="New Group…", command=lambda: self._edit_name(page, new=True))
        if groups:
            choices = tk.Menu(menu, tearoff=False)
            for item in groups:
                choices.add_command(label=item.name, command=lambda g=item: self.assign(page, g),
                                    state="disabled" if item is group else "normal")
            menu.add_cascade(label="Move to Group", menu=choices)
        if group:
            menu.add_command(label="Rename Group…", command=lambda: self._edit_name(page, new=False))
            colors = tk.Menu(menu, tearoff=False)
            for color in GROUP_COLORS:
                colors.add_command(label=color, command=lambda c=color: self._recolor(group, c),
                                   state="disabled" if color == group.color else "normal")
            menu.add_cascade(label="Group Color", menu=colors)
            menu.add_command(label="Remove from Group", command=lambda: self.assign(page, None))
        menu.add_command(label="Close Tab", command=page._close_window)
        if show_documents:
            menu.add_separator()
            for doc in self.pages:
                menu.add_command(label=self._tab_label(doc, full=True), command=lambda d=doc: self.select(d),
                                 state="disabled" if doc is self.active else "normal")

    def _edit_name(self, page, *, new, anchor=None):
        if self.group_editor is not None:
            self.group_editor.destroy()
        group = self.membership.get(page)
        default = tuple(GROUP_COLORS)[len(set(self.membership.values())) % len(GROUP_COLORS)]

        def finish(title, selected_color):
            self.group_editor = None
            if not title or page not in self.pages:
                return
            if new:
                self.assign(page, TabGroup(title, selected_color))
            else:
                group.name, group.color = title, selected_color
                self.master._rfm_application.groups_changed()

        if self.tk.call("tk", "windowingsystem") == "aqua":
            from rfmapping_viewer.macos_tab_group import GroupPopover

            kind, target = ("tab", page) if new else ("group", group)
            bounds = next((rect for item, doc, *rect in self.bar.hit_regions
                           if item == kind and doc is target),
                          (0, 0, 32, self.bar.winfo_height()))
            self.group_editor = GroupPopover(self, bounds, "" if new else group.name,
                                             default if new else group.color, finish)
            return

        editor = self.group_editor = tk.Toplevel(self)
        editor.withdraw()
        editor.title("New Tab Group" if new else "Edit Tab Group")
        editor.transient(self)
        editor.overrideredirect(True)
        editor.resizable(False, False)
        styles = configure_workspace_styles(editor)
        body = ttk.Frame(editor, padding=(16, 12), style=styles.surface)
        body.grid()
        name = tk.StringVar(editor, "" if new else group.name)
        color = tk.StringVar(editor, default if new else group.color)
        ttk.Label(body, text="Group name", style=styles.caption).grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(body, textvariable=name, width=26, style=styles.entry)
        entry.grid(row=1, column=0, sticky="ew", pady=(3, 7))
        palette = ttk.Frame(body, style=styles.surface)
        palette.grid(row=2, column=0, sticky="w")
        for i, (label, fill) in enumerate(GROUP_COLORS.items()):
            radio = tk.Radiobutton(
                palette, text="●", foreground=fill, activeforeground=fill, selectcolor=fill,
                value=label, variable=color, padx=1, pady=0, highlightthickness=0,
                background=styles.background, activebackground=styles.hover,
                takefocus=True, indicatoron=False, width=2, font="TkHeadingFont",
                borderwidth=0, relief="flat", offrelief="flat", overrelief="flat",
            )
            radio.grid(row=0, column=i, padx=(0, 3))
        selected = ttk.Label(body, textvariable=color, style=styles.caption)
        selected.grid(row=3, column=0, sticky="w", pady=(2, 6))

        def save(_event=None):
            title = name.get().strip()
            if not title:
                entry.focus_set()
                return "break"
            finish(title, color.get())
            editor.destroy()
            return "break"

        actions = ttk.Frame(body, style=styles.surface)
        actions.grid(row=4, column=0, sticky="e")
        ttk.Button(actions, text="Cancel", style=styles.button, command=editor.destroy).pack(side="left", padx=(0, 4))
        ttk.Button(actions, text="Done", style=styles.action, default="active", command=save).pack(side="left")
        editor.bind("<Destroy>", lambda event: setattr(self, "group_editor", None) if event.widget is editor else None)
        editor.bind("<Escape>", lambda _event: editor.destroy())
        editor.bind("<Return>", save)
        editor.update_idletasks()
        x, y = anchor or (self.bar.winfo_rootx() + 12,
                          self.bar.winfo_rooty() + self.bar.winfo_height() + 4)
        x = min(x, editor.winfo_screenwidth() - editor.winfo_reqwidth())
        y = min(y, editor.winfo_screenheight() - editor.winfo_reqheight() - 30)
        editor.geometry(f"+{max(0, x)}+{max(0, y)}")
        editor.deiconify()
        editor.lift()
        editor.after_idle(entry.focus_force)
        entry.selection_range(0, "end")

    def _recolor(self, group, color):
        group.color = color
        self.master._rfm_application.groups_changed()

    def assign(self, page, group, *, notify=True):
        previous = self.membership.pop(page, None)
        position = self.pages.index(page)
        self.pages.pop(position)
        # Insert after the destination group. When leaving a group, keep its
        # remaining members contiguous and the detached tab beside them.
        neighbor = group if group in self.membership.values() else previous
        if neighbor is not None:
            siblings = [i for i, doc in enumerate(self.pages) if self.membership.get(doc) is neighbor]
            if siblings:
                position = siblings[-1] + 1
        self.pages.insert(position, page)
        if group is not None:
            self.membership[page] = group
            if page is self.active:
                group.collapsed = False
        if notify:
            self.master._rfm_application.groups_changed()

    def remove(self, page):
        index = self.pages.index(page)
        self.pages.pop(index)
        departed_group = self.membership.pop(page, None)
        if self.active is page:
            self.active = None
        if departed_group is not None and not self.master._rfm_quitting:
            self.master._rfm_application.groups_changed()
        if self.closing:
            return
        if not self.pages:
            self.destroy()
        elif self.active is None:
            self.select(self.pages[min(index, len(self.pages) - 1)])
        else:
            self.refresh()

    def request_close(self):
        if all(page._can_close_document() for page in self.pages):
            self.destroy()
            self.master._rfm_application.quit_if_no_windows()

    def destroy(self):
        self.closing = True
        if self.group_editor is not None:
            self.group_editor.destroy()
        super().destroy()
