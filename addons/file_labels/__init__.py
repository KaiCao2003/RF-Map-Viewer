"""Display and edit labels embedded in an RF document."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import tkinter as tk
from tkinter import messagebox, ttk

from rfmapping_viewer.macos_style import configure_workspace_styles

from .storage import write_labels


def custom_labels(host, document):
    if document.file_labels is not None:
        return document.file_labels
    # The previous release stored labels by canonical RF path. Saving migrates them into the RF.
    key = os.fsencode(os.path.normcase(document.path))
    legacy = host.data_dir / (hashlib.sha256(key).hexdigest() + ".json")
    try:
        values = json.loads(legacy.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise ValueError("Invalid saved file labels.")
    return tuple(values)


def _automatic_labels(document):
    labels = []
    if document.probe_name:
        suffix = document.probe_name.removeprefix("Probe").strip()
        labels.append(f"Probe {suffix}")
    if document.shank_ids:
        title = "Shank" if len(document.shank_ids) == 1 else "Shanks"
        labels.append(f"{title} {', '.join(map(str, document.shank_ids))}")
    return tuple(labels)


def file_labels(host, document):
    return tuple(dict.fromkeys((*_automatic_labels(document), *custom_labels(host, document))))


class LabelEditor(tk.Toplevel):
    def __init__(self, host, document):
        saved = custom_labels(host, document)
        super().__init__(host.root)
        self.host = host
        self.document = document
        self.saved = saved
        self.pending = None
        self.title("File Labels")
        self.minsize(340, 244)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        styles = self.styles = configure_workspace_styles(self)
        self.configure(background=styles.background)
        body = ttk.Frame(self, padding=(16, 14), style=styles.surface)
        body.grid(sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(4, weight=1)
        header = ttk.Label(body, text=document.path.name, style=styles.heading, anchor="w")
        header.grid(row=0, sticky="ew")
        folder = ttk.Label(body, text=str(document.path.parent), style=styles.caption, anchor="w")
        folder.grid(row=1, sticky="ew", pady=(1, 0))
        for label in (header, folder):
            label.configure(wraplength=355)
            label.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(1, e.width)))
        automatic = _automatic_labels(document)
        if automatic:
            ttk.Label(body, text="  ·  ".join(automatic), style=styles.label).grid(
                row=2, sticky="w", pady=(7, 0),
            )
        field_header = ttk.Frame(body, style=styles.surface)
        field_header.grid(row=3, sticky="ew", pady=(14, 5))
        ttk.Label(field_header, text="Custom labels", style=styles.label).pack(side="left")
        ttk.Label(field_header, text="One per line", style=styles.caption).pack(side="right")
        self.field = ttk.Frame(body, style=styles.input_frame, padding=(4, 2))
        self.field.grid(row=4, sticky="nsew")
        self.field.columnconfigure(0, weight=1)
        self.field.rowconfigure(0, weight=1)
        self.editor = tk.Text(self.field, height=4, width=40, wrap="word", undo=True, font="TkTextFont",
                              background=styles.field, foreground=styles.foreground,
                              insertbackground=styles.foreground, relief="flat", borderwidth=0,
                              highlightthickness=0, padx=0, pady=0)
        self.editor.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self.field.bind("<Button-1>", lambda _event: self.editor.focus_set())
        self.editor.bind("<FocusIn>", lambda _event: self.field.state(["focus"]))
        self.editor.bind("<FocusOut>", lambda _event: self.field.state(["!focus"]))
        modifier = "Command" if self.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        self.editor.bind(f"<{modifier}-a>", self.select_all)
        self.editor.insert("1.0", "\n".join(saved))
        footer = ttk.Frame(body, style=styles.surface)
        footer.grid(row=5, sticky="ew", pady=(12, 0))
        footer.columnconfigure(0, weight=1)
        self.status = ttk.Label(footer, style=styles.caption)
        self.status.grid(row=0, column=0, sticky="w")
        self.cancel_button = ttk.Button(footer, text="Cancel", command=self.request_close, style=styles.button)
        self.cancel_button.grid(row=0, column=1, padx=(0, 6))
        self.save_button = ttk.Button(footer, text="Save", command=self.save, style=styles.action)
        self.save_button.grid(row=0, column=2)
        self.protocol("WM_DELETE_WINDOW", self.request_close)
        self.bind("<Escape>", lambda _event: self.request_close())
        self.editor.focus_set()

    def select_all(self, _event):
        self.editor.tag_add("sel", "1.0", "end-1c")
        return "break"

    def can_close(self):
        return self.pending is None

    def request_close(self):
        if self.can_close():
            self.destroy()

    def save(self):
        if self.pending is not None:
            return
        labels = tuple(dict.fromkeys(line.strip() for line in self.editor.get("1.0", "end-1c").splitlines()
                                     if line.strip()))
        if labels == self.saved and (self.document.file_labels is not None or not labels):
            self.destroy()
            return
        if not messagebox.askokcancel(
            "Save labels in the RF file?",
            f'Save labels inside “{self.document.path.name}”?',
            detail="Back up this file before saving. Uninstalling File Labels leaves saved edits "
                   "in place. Without a backup, you’ll need to rerun the original analysis to "
                   "generate a fresh RF file.\n\nOlder viewers and apps without File Labels may "
                   "ignore the labels or be unable to open the updated file.",
            icon="warning", default="cancel", parent=self,
        ):
            return

        self.editor.configure(state="disabled")
        self.save_button.state(["disabled"])
        self.cancel_button.state(["disabled"])
        self.status.configure(text="Saving RF file…")
        executor = ThreadPoolExecutor(max_workers=1)
        self.pending = executor.submit(write_labels, self.document, labels)
        executor.shutdown(wait=False)
        self.after(40, self.finish_save)

    def finish_save(self):
        if not self.pending.done():
            self.after(40, self.finish_save)
            return
        completed, self.pending = self.pending, None
        try:
            completed.result()
        except Exception as error:
            self.editor.configure(state="normal")
            self.save_button.state(["!disabled"])
            self.cancel_button.state(["!disabled"])
            self.status.configure(text="")
            messagebox.showerror("Could not save file labels", str(error), parent=self)
            return
        self.host.labels_saved(self.document.path)
        self.destroy()


def open_tool(host):
    document = host.active_document()
    if document is None:
        messagebox.showinfo("File Labels", "Open an RF map to label it.", parent=host.root)
        return None
    return LabelEditor(host, document)
