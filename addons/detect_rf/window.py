from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

import numpy as np

from rfmapping_viewer.keyboard import bind_action
from rfmapping_viewer.macos_style import configure_workspace_styles

from .analysis import METHODS, detect, open_result, save_as


class DetectionWindow(tk.Toplevel):
    def __init__(self, doc):
        super().__init__(doc.parent)
        self.doc = doc
        self.title(f"Detect RF — {doc.path.name}")
        self.resizable(False, False)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="detect-rf")
        self.job = None
        self.poll_id = None
        self.selection = None
        self.results = {}
        self.method = tk.StringVar(self, next(iter(METHODS)))
        self.polarity = tk.StringVar(self, "Excitatory")
        self.thresholds = {key: tk.StringVar(self, "10" if key == "gaussian" else "1.8") for key in METHODS.values()}
        self.cutoffs = {key: tk.StringVar(self, "2") for key in ("global", "bottom_row")}
        self.smoothing = {key: tk.BooleanVar(self, False) for key in self.cutoffs}
        self.overlay = tk.BooleanVar(self, True)
        self.overlap = tk.BooleanVar(self, False)
        self.context_text = tk.StringVar(self)
        self.status = tk.StringVar(self)
        styles = configure_workspace_styles(self)
        self.configure(background=styles.background)
        frame = ttk.Frame(self, padding=14, style=styles.surface)
        frame.grid(sticky="nsew")
        ttk.Label(frame, textvariable=self.context_text, style=styles.heading).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        for row, (label, variable, values, callback) in enumerate((
            ("Method", self.method, tuple(METHODS), self.show_method),
            ("Polarity", self.polarity, ("Excitatory", "Inhibitory"), self.change_polarity),
        ), start=1):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
            combo = ttk.Combobox(frame, state="readonly", textvariable=variable, values=values, width=23)
            combo.grid(row=row, column=1, columnspan=2, sticky="ew", pady=2)
            combo.bind("<<ComboboxSelected>>", callback)
        self.threshold_label = ttk.Label(frame)
        self.threshold_label.grid(row=3, column=0, sticky="w")
        self.threshold_entry = ttk.Entry(frame, width=8)
        self.threshold_entry.grid(row=3, column=1, sticky="w", pady=2)
        self.drop_label = ttk.Label(frame, text="Drop clusters ≤ (bins)")
        self.drop_label.grid(row=4, column=0, sticky="w", padx=(0, 12))
        self.drop_entry = ttk.Entry(frame, width=8)
        self.drop_entry.grid(row=4, column=1, sticky="w", pady=2)
        self.smooth_button = ttk.Checkbutton(frame, text="Smooth once")
        self.smooth_button.grid(row=4, column=2, sticky="w")
        options = ttk.Frame(frame)
        options.grid(row=5, column=0, columnspan=3, sticky="w", pady=6)
        ttk.Checkbutton(options, text="Overlay", variable=self.overlay, command=self.present).pack(side="left")
        self.overlap_button = ttk.Checkbutton(options, text="Highlight overlap", variable=self.overlap, command=self.present)
        self.overlap_button.pack(side="left", padx=8)
        ttk.Label(frame, textvariable=self.status, wraplength=335).grid(row=6, column=0, columnspan=3, sticky="w")
        actions = ttk.Frame(frame)
        actions.grid(row=7, column=0, columnspan=3, sticky="e", pady=(10, 0))
        self.open_button = ttk.Button(actions, text="Open Result…", command=self.open_file)
        self.open_button.pack(side="left")
        self.save_button = ttk.Button(actions, text="Save As…", command=self.save)
        self.save_button.pack(side="left", padx=6)
        self.detect_button = ttk.Button(actions, text="Detect", command=self.run, style=styles.action)
        self.detect_button.pack(side="left")
        bind_action(self, "s", self.save_button.invoke)
        for key in METHODS.values():
            variables = [self.thresholds[key]] + ([self.cutoffs[key], self.smoothing[key]] if key in self.cutoffs else [])
            for variable in variables:
                variable.trace_add("write", lambda *args, method=key: self.parameters_changed(method))
        self.show_method()
        self.refresh_context()

    @property
    def key(self):
        return METHODS[self.method.get()]

    def show_method(self, _event=None):
        gaussian = self.key == "gaussian"
        self.threshold_label.configure(text="Minimum ΔBIC" if gaussian else "Threshold (SD)")
        self.threshold_entry.configure(textvariable=self.thresholds[self.key])
        if gaussian:
            self.drop_label.grid_remove()
            self.drop_entry.grid_remove()
            self.smooth_button.grid_remove()
        else:
            self.drop_label.grid()
            self.drop_entry.configure(textvariable=self.cutoffs[self.key])
            self.drop_entry.grid()
            self.smooth_button.configure(variable=self.smoothing[self.key])
            self.smooth_button.grid()
        self.present()

    def parameters_changed(self, key):
        self.results.pop(key, None)
        self.present()

    def change_polarity(self, _event=None):
        self.results.clear()
        for key in self.cutoffs:
            self.thresholds[key].set("1.8" if self.polarity.get() == "Excitatory" else "1")
            self.cutoffs[key].set("2" if self.polarity.get() == "Excitatory" else "3")
        self.present()

    def refresh_context(self):
        try:
            selection = self.doc.rf_selection()
            t0, t1 = selection.time_range_s
            text = f"Unit {selection.unit_id} · {t0*1000:g}–{t1*1000:g} ms"
        except ValueError as error:
            selection, text = None, str(error)
        self.context_text.set(text)
        if self.selection != selection:
            self.results.clear()
            self.selection = selection
            self.present()
        self.detect_button.state(["!disabled"] if selection is not None and self.job is None else ["disabled"])
        self.open_button.state(["!disabled"] if selection is not None and self.job is None else ["disabled"])

    def settings_key(self):
        key = self.key
        return (self.selection, self.polarity.get().lower(), key, self.thresholds[key].get(),
                self.cutoffs[key].get() if key in self.cutoffs else "",
                self.smoothing[key].get() if key in self.smoothing else False)

    def run(self):
        self.refresh_context()
        if self.selection is None or self.job is not None:
            return
        token = self.settings_key()
        _, polarity, key, threshold_text, cutoff_text, smooth = token
        try:
            threshold = float(threshold_text)
            if not np.isfinite(threshold) or threshold < 0 or (threshold == 0 and key != "gaussian"):
                raise ValueError
            cutoff = 0 if key == "gaussian" else int(cutoff_text)
            if cutoff < 0:
                raise ValueError
        except ValueError:
            self.status.set("Enter a nonnegative ΔBIC." if key == "gaussian" else "Enter a positive SD threshold and a nonnegative whole-bin cutoff.")
            return
        try:
            _, source, period = self.doc.rf_detection_input()
        except (KeyError, OSError, ValueError) as error:
            self.status.set(str(error))
            return
        self.job = self.executor.submit(detect, source, period, key, polarity, threshold, cutoff, smooth)
        self.refresh_context()
        self.status.set("Detecting…")
        self.poll_id = self.after(35, self.finish, token)

    def finish(self, token):
        if not self.job.done():
            self.poll_id = self.after(35, self.finish, token)
            return
        job, self.job, self.poll_id = self.job, None, None
        self.refresh_context()
        selection, polarity, key, threshold, cutoff, smooth = token
        if (selection == self.selection and polarity == self.polarity.get().lower()
                and threshold == self.thresholds[key].get()
                and (key == "gaussian" or (cutoff == self.cutoffs[key].get() and smooth == self.smoothing[key].get()))):
            try:
                self.results[key] = job.result()
            except Exception as error:
                self.present()
                self.status.set(str(error))
                return
        self.present()

    def present(self):
        result = self.results.get(self.key)
        self.save_button.state(["disabled"] if result is None else ["!disabled"])
        self.overlap_button.state(["!disabled"] if result is not None and len(self.results) > 1 else ["disabled"])
        if result is None or self.selection is None:
            self.doc.clear_rf_overlay()
            self.status.set("Detecting…" if self.job else "")
            return
        uid = self.selection.unit_id
        mask = result.for_unit(uid)
        center = result.for_unit(uid, center_only=True)
        count = int(mask.sum())
        text = f"{count} RF bins" if count else "No RF detected"
        if self.key == "gaussian":
            text += f" · ΔBIC {result.manifest['gaussian']['delta_bic']:.1f}"
        intersection = None
        if self.overlap.get() and len(self.results) > 1:
            intersection = np.logical_and.reduce([item.for_unit(uid) for item in self.results.values()])
            text += f" · {int(intersection.sum())} shared by {len(self.results)} methods"
        self.status.set(text)
        if self.overlay.get():
            self.doc.set_rf_overlay(self.selection, mask, center, intersection)
        else:
            self.doc.clear_rf_overlay()

    def save(self):
        self.refresh_context()
        result = self.results.get(self.key)
        if result is None:
            return
        name = f"{self.doc.path.stem}_unit{self.selection.unit_id}_{self.key}_{self.polarity.get().lower()}.npz"
        source = self.selection.source
        path = filedialog.asksaveasfilename(parent=self, title="Save RF detection", initialdir=source.path.parent,
                                          initialfile=name, defaultextension=".npz", filetypes=[("RF detection", "*.npz")])
        if path:
            try:
                source.verify_path()
                save_as(result, path, source.path)
                self.status.set(f"Saved {Path(path).name}")
            except (OSError, RuntimeError, ValueError) as error:
                self.status.set(str(error))

    def open_file(self):
        self.refresh_context()
        if self.selection is None:
            return
        path = filedialog.askopenfilename(parent=self, title="Open RF detection", initialdir=self.doc.path.parent,
                                         filetypes=[("RF detection", "*.npz")])
        if not path:
            return
        try:
            selection = self.doc.rf_selection()
            result, key, polarity = open_result(Path(path), self.doc, selection)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return
        if self.polarity.get().lower() != polarity:
            self.polarity.set(polarity.title())
            self.change_polarity()
        self.method.set(next(label for label, method in METHODS.items() if method == key))
        params = result.manifest["parameters"]
        self.thresholds[key].set(str(params["min_delta_bic" if key == "gaussian" else "cluster_forming_z"]))
        if key in self.cutoffs:
            self.cutoffs[key].set(str(params["drop_bins"]))
            self.smoothing[key].set("spatial_preprocessing" in result.manifest)
        self.results[key] = result
        self.show_method()

    def destroy(self):
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.doc.clear_rf_overlay()
        super().destroy()
