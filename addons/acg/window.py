"""Single-unit ACG for a chosen recording or an open RF document."""

from __future__ import annotations

import queue
import threading
from pathlib import Path

from rfmapping_viewer.constants import _RECORDING_SESSION_RE
from rfmapping_viewer.keyboard import bind_action, command_modifier_mask
from rfmapping_viewer.macos_style import configure_workspace_styles
from rfmapping_viewer.tk_support import filedialog, messagebox, tk, ttk

from .analysis import available_probes, available_unit_ids, compute_autocorrelogram, make_autocorrelogram_figure


def _run(operation, arguments, results):
    try:
        result = operation(*arguments)
    except Exception as error:
        results.put((None, str(error)))
    else:
        results.put((result, None))


class AutocorrelogramWindow(tk.Toplevel):
    def __init__(self, master, document):
        super().__init__(master)
        self.title(f"Autocorrelogram — {document.path.name}" if document is not None else "Autocorrelogram")
        self.geometry("720x500")
        self.minsize(580, 340)
        self.document = document
        self.session = None
        self.probe = tk.StringVar(self)
        self.unit = tk.StringVar(self)
        self.bin_ms = tk.StringVar(self, value="1")
        self.window_ms = tk.StringVar(self, value="50")
        self._request = None
        self._generation = 0
        self._poll_after = None
        self._results = queue.SimpleQueue()
        self._canvas = None
        self._build()
        bind_action(self, "s", self.save_button.invoke)
        self._bind_unit_arrows(self)

    def _build(self):
        styles = configure_workspace_styles(self)
        body = ttk.Frame(self, style=styles.surface, padding=14)
        body.pack(expand=True, fill="both")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(3, weight=1)
        header = ttk.Frame(body, style=styles.surface)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        self.heading = ttk.Label(header, style=styles.heading)
        self.heading.grid(row=0, column=0, sticky="w")
        self.save_button = ttk.Button(header, text="Save…", command=self._save, style=styles.button, state="disabled")
        self.save_button.grid(row=0, column=1)

        controls = ttk.Frame(body, style=styles.surface)
        controls.grid(row=2, column=0, sticky="w", pady=(8, 12))
        for column, (label, variable, choices) in enumerate((
            ("Bin (ms)", self.bin_ms, ("0.25", "0.5", "1", "2", "5")),
            ("Window ± (ms)", self.window_ms, ("10", "25", "50", "100", "250")),
        )):
            ttk.Label(controls, text=label, style=styles.label).grid(row=0, column=column * 2, padx=(0, 4))
            combo = ttk.Combobox(controls, textvariable=variable, values=choices, width=5, state="readonly")
            combo.grid(row=0, column=column * 2 + 1, padx=(0, 12))
            combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
            self._bind_unit_arrows(combo)
        self.source_controls = ttk.Frame(body, style=styles.surface)
        self.source_controls.grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.choose_button = ttk.Button(self.source_controls, text="Choose session…", style=styles.button,
                                        command=self._choose_session)
        self.choose_button.grid(row=0, column=0, padx=(0, 12))
        self.probe_label = ttk.Label(self.source_controls, text="Probe", style=styles.label)
        self.probe_label.grid(row=0, column=1, padx=(0, 4))
        self.probe_combo = ttk.Combobox(self.source_controls, values=("A", "B"), textvariable=self.probe,
                                        width=3, state="readonly")
        self.probe_combo.grid(row=0, column=2, padx=(0, 12))
        self.probe_combo.bind("<<ComboboxSelected>>", self._probe_changed)
        self._bind_unit_arrows(self.probe_combo)
        if self.document is None:
            self.probe_combo.configure(values=(), state="disabled")
            ttk.Label(self.source_controls, text="Unit", style=styles.label).grid(row=0, column=3, padx=(0, 4))
            self.unit_combo = ttk.Combobox(self.source_controls, textvariable=self.unit, width=7, state="disabled")
            self.unit_combo.grid(row=0, column=4)
            self.unit_combo.bind("<<ComboboxSelected>>", lambda _event: self.refresh())
            self._bind_unit_arrows(self.unit_combo)

        self.plot = ttk.Frame(body, style=styles.surface)
        self.plot.grid(row=3, column=0, sticky="nsew")
        self.plot.columnconfigure(0, weight=1)
        self.plot.rowconfigure(0, weight=1)
        self.notice = ttk.Label(self.plot, style=styles.label, wraplength=480, justify="center", anchor="center")
        self.notice.grid(row=0, column=0, sticky="nsew")
        self.retry_button = ttk.Button(self.plot, text="Retry", style=styles.button,
                                      command=lambda: self.refresh(force=True))
        self.retry_button.grid(row=1, column=0)
        self.retry_button.grid_remove()

    def _bind_unit_arrows(self, widget):
        # Bind pickers before their entry-class cursor bindings, and the window for other controls.
        widget.bind("<Left>", self._unit_arrow)
        widget.bind("<Right>", self._unit_arrow)

    def _unit_arrow(self, event):
        system = self.tk.call("tk", "windowingsystem")
        if event.state & (command_modifier_mask(system) | 0x0001):
            return None
        if isinstance(event.widget, ttk.Combobox) and event.widget.instate(["pressed"]):
            return None
        delta = 1 if event.keysym == "Right" else -1
        if self.document is None:
            index = self.unit_combo.current()
            count = len(self.unit_combo["values"])
            if index >= 0 and count > 1:
                self.unit_combo.current((index + delta) % count)
                self.refresh()
        else:
            self._step_document_unit(delta)
        return "break"

    def _step_document_unit(self, delta):
        doc = self.document
        current = doc.selected_unit_id
        if current is None:
            return
        units = doc.visible_unit_ids
        try:
            index = units.index(current)
        except ValueError:
            # A synced selection can be absent from this document.
            index = -1 if delta > 0 else 0
        for offset in range(1, len(units) + 1):
            unit = units[(index + delta * offset) % len(units)]
            if unit == current:
                break
            # The document may further restrict navigation to a spatial selection.
            if doc.select_visible_unit(unit):
                self.refresh()
                break

    def set_source(self, probe, *, force=False):
        session = next((p for p in self.document.path.parents if _RECORDING_SESSION_RE.fullmatch(p.name)), None)
        if session is not None:
            self.session = session
            self.choose_button.grid_remove()
        else:
            self.choose_button.grid()
        probe = str(probe).upper().removeprefix("PROBE").strip(" _-")
        if probe in ("A", "B"):
            self.probe.set(probe)
            self.probe_combo.grid_remove()
            self.probe_label.grid_remove()
        else:
            if not self.probe_combo.winfo_manager():
                self.probe.set("")
            self.probe_combo.grid()
            self.probe_label.grid()
        if self.choose_button.winfo_manager() or self.probe_combo.winfo_manager():
            self.source_controls.grid()
        else:
            self.source_controls.grid_remove()
        self.refresh(force=force)

    def _choose_session(self):
        initialdir = self.session or (self.document.path.parent if self.document is not None else None)
        path = filedialog.askdirectory(parent=self, title="Choose recording session folder", initialdir=initialdir)
        if path and self.winfo_exists():
            if not _RECORDING_SESSION_RE.fullmatch(Path(path).name):
                messagebox.showerror("Recording session", "Choose the recording folder named YYMMDD_N.", parent=self)
                return
            self.session = Path(path)
            if self.document is None:
                self.probe.set("")
                self.probe_combo.configure(values=(), state="disabled")
            self._probe_changed(force=True)

    def _probe_changed(self, _event=None, *, force=False):
        if self.document is None:
            self.unit.set("")
            self.unit_combo.configure(values=(), state="disabled")
        self.refresh(force=force)

    def _next_request(self, probe, unit):
        if self.document is not None and (unit is None or not self.document.can_select_unit(unit)):
            return None, "Select a unit available in this RF map."
        if self.session is None:
            return None, "Choose a recording session to view its spike autocorrelogram."
        if not probe:
            if self.document is not None:
                return None, "Choose the recording probe for this RF map."
            return ("probes", (self.session,)), "Finding recording probes…"
        if unit is None:
            return ("units", (self.session, probe)), f"Loading units from Probe{probe}…"
        return ("plot", (
            self.session, probe, unit, float(self.bin_ms.get()) / 1000, float(self.window_ms.get()) / 1000,
        )), "Computing autocorrelogram…"

    def refresh(self, *, force=False):
        if self.document is not None:
            unit = self.document.selected_unit_id
        else:
            unit = int(self.unit.get()) if self.unit.get() else None
        probe = self.probe.get()
        parts = [f"Unit {unit}"] if unit is not None else []
        if probe:
            parts.append(f"Probe{probe}")
        if self.session:
            parts.append(self.session.name)
        self.heading.configure(text=" · ".join(parts) or "Autocorrelogram")
        request, notice = self._next_request(probe, unit)
        if request == self._request and not force:
            if request is None:
                self.notice.configure(text=notice)
            return
        self._generation += 1
        self._request = request
        self.save_button.state(["disabled"])
        self.retry_button.grid_remove()
        self._retire_canvas(keep_focus=True)
        self.notice.configure(text=notice)
        self.notice.grid()
        if request is not None and self._poll_after is None:
            self._start()

    def _start(self):
        task, arguments = self._request
        operation = {"probes": available_probes, "units": available_unit_ids, "plot": compute_autocorrelogram}[task]
        threading.Thread(target=_run, args=(operation, arguments, self._results), name="autocorrelogram", daemon=True).start()
        self._poll_after = self.after(40, self._poll, self._generation)

    def _poll(self, generation):
        try:
            result, error = self._results.get_nowait()
        except queue.Empty:
            self._poll_after = self.after(40, self._poll, generation)
            return
        # A completed worker can wake before the workspace's queued selection refresh.
        self.refresh()
        self._poll_after = None
        if generation != self._generation:
            if self._request is not None:
                self._start()
            return
        if error is None:
            try:
                task, _ = self._request
                if task == "probes":
                    if not result:
                        raise ValueError("No probe has both ADC spike times and Kilosort cluster assignments in this session.")
                    self.probe_combo.configure(values=result, state="readonly")
                    self.probe_combo.current(0)
                    self._probe_changed()
                elif task == "units":
                    if not result:
                        raise ValueError(f"Probe{self.probe.get()} has no sorted units.")
                    self.unit_combo.configure(values=result, state="readonly")
                    self.unit_combo.current(0)
                    self.refresh()
                else:
                    self._show_figure(result)
            except Exception as exc:
                error = str(exc)
        if error is not None:
            self.notice.configure(text=error)
            self.retry_button.grid()

    def _show_figure(self, result):
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

        _, (session, probe, _, bin_size, window_size) = self._request
        figure = make_autocorrelogram_figure(result, session, probe, bin_size, window_size)
        if self.tk.call("tk", "windowingsystem") == "x11":
            # Xft can load a different FreeType before Matplotlib. Draw glyph outlines on X11.
            from matplotlib.patheffects import Normal
            from matplotlib.text import Text

            for label in figure.findobj(Text):
                label.set_path_effects([Normal()])
        canvas = FigureCanvasTkAgg(figure, master=self.plot)
        self._canvas = canvas
        try:
            canvas.draw()
            canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")
        except Exception:
            self._retire_canvas()
            raise
        self.notice.grid_remove()
        self.save_button.state(["!disabled"])

    def _retire_canvas(self, *, keep_focus=False):
        canvas = self._canvas
        if canvas is None:
            return
        self._canvas = None
        widget = canvas.get_tk_widget()
        if keep_focus and str(self.tk.call("focus")) == str(widget):
            # While the next plot computes, repeated arrow keys still belong to this window.
            self.focus_set()
        if canvas._idle_draw_id is not None:
            widget.after_cancel(canvas._idle_draw_id)
            canvas._idle_draw_id = None
        widget.destroy()
        # Break the Figure–canvas cycle so Tk's PhotoImage is released on this thread.
        canvas.figure.set_canvas(None)

    def _save(self):
        self.refresh()
        if self._canvas is None:
            return
        generation = self._generation
        _, (session, probe, unit, _, _) = self._request
        path = filedialog.asksaveasfilename(
            parent=self, title="Save autocorrelogram", initialfile=f"{session.name}_Probe{probe}_unit{unit}_acg.png",
            defaultextension=".png", filetypes=(("PNG image", "*.png"), ("PDF document", "*.pdf"), ("SVG image", "*.svg")),
        )
        if path and self.winfo_exists():
            self.refresh()
            if generation == self._generation:
                try:
                    self._canvas.figure.savefig(path, dpi=200, facecolor="white", transparent=False)
                except (OSError, ValueError) as error:
                    messagebox.showerror("Save autocorrelogram", str(error), parent=self)

    def destroy(self):
        if self._poll_after is not None:
            self.after_cancel(self._poll_after)
            self._poll_after = None
        self._retire_canvas()
        super().destroy()
