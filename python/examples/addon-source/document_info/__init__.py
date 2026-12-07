"""An API 1 command that reads metadata from the active RF document."""

import tkinter as tk
from tkinter import ttk


def open_tool(host):
    document = host.active_document()
    window = tk.Toplevel(host.root)
    window.title("Document Info")
    if document is None:
        details = "Open an RF document to view its probe and shanks."
    else:
        shanks = ", ".join(str(number) for number in document.shank_ids)
        details = f"{document.path.name}\nProbe: {document.probe_name or 'Unknown'}\nShanks: {shanks or 'Unknown'}"
    ttk.Label(window, text=details, padding=16).pack()
    return window
