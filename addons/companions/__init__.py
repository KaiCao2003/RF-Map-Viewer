"""Probe and waveform generator for the RF Map Viewer Add-ons menu."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, SimpleQueue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .generate import generate

try:
    from .controls import bind_action, heading_font, symbol_options
except ModuleNotFoundError:  # Source checkout; released ZIPs carry controls.py alongside this module.
    from addons._shared.controls import bind_action, heading_font, symbol_options


def open_tool(application):
    window = tk.Toplevel(application.root)
    window.title("Generate probe and waveform files")
    aqua = window.tk.call("tk", "windowingsystem") == "aqua"
    window.minsize(560, 450)
    frame = ttk.Frame(window, padding=(20, 16))
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    inputs = {}
    field_labels = []

    def section(row, title):
        if row:
            ttk.Separator(frame).grid(row=row - 1, column=0, sticky="ew", pady=12)
        ttk.Label(frame, text=title, font=heading_font(window)).grid(row=row, column=0, sticky="w", pady=(0, 4))
        group = ttk.Frame(frame)
        group.grid(row=row + 1, column=0, sticky="ew")
        group.columnconfigure(1, weight=1)
        return group

    def field(group, row, label, key, initial="", chooser=None):
        field_label = ttk.Label(group, text=label)
        field_label.grid(row=row, column=0, sticky="w", padx=(0, 14), pady=3)
        field_labels.append(field_label)
        value = inputs[key] = tk.StringVar(window, initial)
        ttk.Entry(group, textvariable=value, width=38).grid(row=row, column=1, sticky="ew")
        if chooser:
            def browse():
                path = chooser(parent=window, title=label)
                if path:
                    value.set(path)
            options = symbol_options(window, "folder")
            ttk.Button(group, text="Browse…", command=browse, **options).grid(row=row, column=2, padx=(6, 0))

    files = section(0, "Recording")
    field(files, 0, "Kilosort folder", "source", chooser=filedialog.askdirectory)
    field(files, 1, "Output folder", "destination", chooser=filedialog.askdirectory)
    probe = tk.StringVar(window, "ProbeA")
    ttk.Label(files, text="Probe").grid(row=2, column=0, sticky="w", pady=3)
    ttk.Combobox(files, textvariable=probe, values=("ProbeA", "ProbeB"), state="readonly",
                 width=10).grid(row=2, column=1, sticky="w")

    options = section(3, "Outputs")
    boxes = ttk.Frame(options)
    boxes.grid(row=0, column=0, columnspan=3, sticky="w")
    flags = {}
    for label, key in (("Probe positions", "positions"), ("Waveforms", "waveforms"), ("Good units only", "good_only")):
        flags[key] = tk.BooleanVar(window, True)
        ttk.Checkbutton(boxes, text=label, variable=flags[key]).pack(side="left", padx=(0, 12))
    flags["single_shank"] = tk.BooleanVar(window, False)
    ttk.Checkbutton(options, text="Single-shank probe (when channel_shanks.npy is absent)",
                    variable=flags["single_shank"]).grid(row=1, column=0, columnspan=3, sticky="w", pady=(3, 0))

    waveform = section(6, "Waveform recording")
    field(waveform, 0, "Raw AP binary", "raw_file", chooser=filedialog.askopenfilename)
    field(waveform, 1, "Channels including sync", "raw_channels")
    field(waveform, 2, "Sampling rate (Hz)", "sample_rate", "30000")
    field(waveform, 3, "AP gain (µV/count)", "gain")
    label_width = max(label.winfo_reqwidth() for label in field_labels) + 14
    for group in (files, waveform):
        group.columnconfigure(0, minsize=label_width)
    ttk.Label(waveform, text="Use an aligned little-endian int16 recording. Each waveform spans "
              "0.5 ms before to 1.5 ms after its spike.", font="TkSmallCaptionFont", wraplength=490,
              justify="left").grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))
    ttk.Separator(frame).grid(row=8, column=0, sticky="ew", pady=(12, 8))
    footer = ttk.Frame(frame)
    footer.grid(row=9, column=0, sticky="ew")
    footer.columnconfigure(0, weight=1)
    status = tk.StringVar(window, "")
    feedback = ttk.Label(footer, textvariable=status, font="TkSmallCaptionFont", width=1, justify="left")
    feedback.grid(row=0, column=0, sticky="ew", padx=(0, 10))
    feedback.bind("<Configure>", lambda e: feedback.configure(wraplength=max(1, e.width)))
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

    button = ttk.Button(footer, text="Generate", command=start, default="active" if aqua else "normal")
    button.grid(row=0, column=1, sticky="e")
    bind_action(window, "Return", button.invoke)
    bind_action(window, "w", close)
    window.can_close = can_close
    window.bind("<Destroy>", lambda event: executor.shutdown(wait=False) if event.widget is window else None, add="+")
    window.protocol("WM_DELETE_WINDOW", close)
    return window
