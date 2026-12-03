"""Select the open documents to synchronize with the current document."""

from __future__ import annotations

from collections import Counter

from rfmapping_viewer.macos_style import configure_workspace_styles
from rfmapping_viewer.tk_support import tk, ttk


class SyncGroupPicker(tk.Toplevel):
    def __init__(self, session, owner, documents):
        super().__init__(owner.parent)
        self.session = session
        self.owner = owner
        self.title("Sync documents")
        self.transient(owner.parent.winfo_toplevel())
        styles = configure_workspace_styles(self)
        self.configure(background=styles.background)
        content = ttk.Frame(self, padding=(20, 18), style=styles.surface)
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(2, weight=1)
        is_aqua = self.tk.call("tk", "windowingsystem") == "aqua"
        modifier = "Command" if is_aqua else "Ctrl"
        ttk.Label(
            content, text=f"Sync with {owner.path.name}", style=styles.heading, wraplength=520,
        ).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(
            content, text=f"{modifier}-click to select multiple documents.", style=styles.caption,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 14))

        columns = [("file", "Document", 210), ("folder", "Folder", 180),
                   ("labels", "Labels", 180), ("group", "Sync group", 105)]
        self.tree = ttk.Treeview(
            content, columns=[key for key, _, _ in columns], show="headings",
            style=styles.tree, selectmode="extended", height=min(10, max(3, len(documents) - 1)),
        )
        for key, title, width in columns:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, stretch=key != "group")
        self.tree.grid(row=2, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(content, orient="vertical", command=self.tree.yview)
        scroll.grid(row=2, column=1, sticky="ns")

        def scroll_range(first, last):
            scroll.set(first, last)
            if float(first) <= 0.0 and float(last) >= 1.0:
                scroll.grid_remove()
            else:
                scroll.grid()

        self.tree.configure(yscrollcommand=scroll_range)
        self.documents = {}
        self.tree.bind("<Control-Button-1>", self._toggle_row)
        if is_aqua:
            self.tree.bind("<Command-Button-1>", self._toggle_row)

        buttons = ttk.Frame(content, style=styles.surface)
        buttons.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(15, 0))
        self.leave_button = ttk.Button(buttons, text="Leave group", style=styles.metric_button, command=self._leave)
        self.apply_button = ttk.Button(buttons, text="Sync selected", style=styles.action, command=self._apply)
        self.apply_button.pack(side="right")
        ttk.Button(buttons, text="Cancel", style=styles.button, command=self.destroy).pack(side="right", padx=6)
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)
        self.refresh_documents(documents, initial=True)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<Return>", self._apply)
        self.grab_set()
        self.tree.focus_set()

    def refresh_documents(self, documents, *, initial=False):
        group = self.session.group_for(self.owner)
        if initial:
            selected = set(group.baselines) if group is not None else set()
        else:
            selected = {self.documents[item] for item in self.tree.selection()}
        self.tree.delete(*self.tree.get_children())
        self.documents.clear()
        show_labels = any(doc.labels for doc in documents)
        columns = ("file", "folder", "labels", "group") if show_labels else ("file", "folder", "group")
        self.tree.configure(displaycolumns=columns)
        copies = Counter(doc.path for doc in documents)
        for index, doc in enumerate(documents, 1):
            if doc is self.owner:
                continue
            path = doc.path
            name = f"{path.name} ({index})" if copies[path] > 1 else path.name
            membership = self.session.group_for(doc)
            values = (name, str(path.parent), " · ".join(doc.labels), membership.number if membership else "—")
            row = self.tree.insert("", "end", values=values)
            self.documents[row] = doc
            if doc in selected:
                self.tree.selection_add(row)
        if group is not None:
            self.leave_button.pack(side="left")
        else:
            self.leave_button.pack_forget()
        self._selection_changed()

    def _toggle_row(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            self.tree.focus(item)
            self.tree.selection_toggle(item)
        return "break"

    def _selection_changed(self, _event=None):
        self.apply_button.state(["!disabled"] if self.tree.selection() else ["disabled"])

    def _apply(self, _event=None):
        selected = [self.documents[item] for item in self.tree.selection()]
        if selected:
            self.session.set_partners(self.owner, selected)
            self.destroy()
        return "break"

    def _leave(self):
        self.session.leave(self.owner)
        self.destroy()

    def destroy(self):
        self.session.picker = None
        super().destroy()
