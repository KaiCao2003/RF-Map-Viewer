"""Probe and waveform generator for the RF Map Viewer Add-ons menu."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, SimpleQueue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .generate import generate


def open_tool(application):
    window = tk.Toplevel(application.root)
    window.title("Generate probe and waveform files")
    frame = ttk.Frame(window, padding=14)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(1, weight=1)
    inputs = {}

    def field(row, label, key, initial="", chooser=None):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=3)
        value = inputs[key] = tk.StringVar(window, initial)
        ttk.Entry(frame, textvariable=value, width=40).grid(row=row, column=1, sticky="ew")
        if chooser:
            def browse():
                path = chooser(parent=window, title=label)
                if path:
                    value.set(path)
            ttk.Button(frame, text="Browse…", command=browse).grid(row=row, column=2, padx=(6, 0))

    field(0, "Kilosort folder", "source", chooser=filedialog.askdirectory)
    field(1, "Output folder (e.g. session/data)", "destination", chooser=filedialog.askdirectory)
    probe = tk.StringVar(window, "ProbeA")
    ttk.Label(frame, text="Probe").grid(row=2, column=0, sticky="w")
    ttk.Combobox(frame, textvariable=probe, values=("ProbeA", "ProbeB"), state="readonly",
                 width=10).grid(row=2, column=1, sticky="w")
    boxes = ttk.Frame(frame)
    boxes.grid(row=3, columnspan=3, sticky="w", pady=6)
    flags = {}
    for label, key, default in (("Probe positions", "positions", True), ("Waveforms", "waveforms", True),
                                ("Good units only", "good_only", True)):
        flags[key] = tk.BooleanVar(window, default)
        ttk.Checkbutton(boxes, text=label, variable=flags[key]).pack(side="left", padx=(0, 10))
    flags["single_shank"] = tk.BooleanVar(window, False)
    ttk.Checkbutton(frame, text="Single-shank probe (when channel_shanks.npy is absent)",
                    variable=flags["single_shank"]).grid(row=4, columnspan=3, sticky="w")
    ttk.Label(frame, text="Waveforms use 0.5 ms before and 1.5 ms after each spike in the aligned AP recording.",
              wraplength=520).grid(row=5, columnspan=3, sticky="w", pady=(10, 4))
    field(6, "Raw AP binary (int16, little-endian)", "raw_file", chooser=filedialog.askopenfilename)
    field(7, "Raw channels per frame (include sync)", "raw_channels")
    field(8, "Sampling rate (Hz)", "sample_rate", "30000")
    field(9, "AP gain (µV per count)", "gain")
    status = tk.StringVar(window, "")
    ttk.Label(frame, textvariable=status, wraplength=520).grid(row=10, columnspan=3, sticky="w", pady=6)
    progress = SimpleQueue()
    executor = ThreadPoolExecutor(max_workers=1)
    running = None

    def poll():
        try:
            while True:
                status.set(progress.get_nowait())
        except Empty:
            pass
        if not running.done():
            window.after(100, poll)
            return
        try:
            paths = running.result()
        except Exception as exc:
            status.set("Generation failed.")
            messagebox.showerror(window.title(), str(exc), parent=window)
        else:
            status.set("Saved " + "\n".join(str(path) for path in paths))
        button.state(["!disabled"])

    def start():
        nonlocal running
        settings = {key: value.get() for key, value in flags.items()}
        values = {key: value.get().strip() for key, value in inputs.items()}
        if not all(values[key] and Path(values[key]).is_dir() for key in ("source", "destination")):
            messagebox.showerror(window.title(), "Choose existing Kilosort and output folders.", parent=window)
            return
        if settings["waveforms"]:
            try:
                settings.update(raw_file=values["raw_file"], raw_channels=int(values["raw_channels"]),
                                sample_rate=float(values["sample_rate"]), gain=float(values["gain"]))
            except ValueError:
                messagebox.showerror(window.title(), "Enter the channel count, sampling rate and AP gain.", parent=window)
                return
        button.state(["disabled"])
        status.set("Reading Kilosort data…")
        running = executor.submit(generate, values["source"], values["destination"], probe.get(),
                                  progress=progress.put, **settings)
        window.after(100, poll)

    def can_close():
        if running is not None and not running.done():
            messagebox.showinfo(window.title(), "Generation is in progress.", parent=window)
            return False
        return True

    def close():
        if can_close():
            window.destroy()

    button = ttk.Button(frame, text="Generate", command=start)
    button.grid(row=11, column=2, sticky="e")
    window.can_close = can_close
    window.bind("<Destroy>", lambda event: executor.shutdown(wait=False) if event.widget is window else None, add="+")
    window.protocol("WM_DELETE_WINDOW", close)
    return window
