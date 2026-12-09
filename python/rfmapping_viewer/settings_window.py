"""Native editor for viewer preferences."""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Sequence

from rfmapping_viewer.constants import (
    DEFAULT_HD_DISPLAY_BINS,
    PALETTES,
    POLAR_RADIUS_MODES,
    TUNING_LAYOUTS,
    TUNING_PLOT_MODES,
    VALUE_MODES,
    VIEWER_TABS,
    WAVEFORM_CHANNEL_MODE_BY_LABEL,
    WAVEFORM_CHANNEL_MODE_LABELS,
    WINDOW_SYNC_OPTIONS,
)
from rfmapping_viewer.display import format_ms
from rfmapping_viewer.keyboard import bind_action
from rfmapping_viewer.macos_style import apply_macos_window_style, configure_workspace_styles, symbol_options
from rfmapping_viewer.rf_results import (
    DEFAULT_RF_RESULT_LAYOUT_PATTERN,
    rf_result_path,
    validate_rf_result_layout_pattern,
)
from rfmapping_viewer.settings import (
    RF_RESULT_OVERLAY_LAYERS,
    RF_RESULT_OVERLAY_STYLES,
    SyncOverlayLayers,
    ViewerSettings,
    is_hex_color,
    normalize_hd_bin_count,
)
from rfmapping_viewer.tk_support import scroll_canvas_precise, scrollable_form, tk, ttk

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rfmapping_gui import RFMViewer
    from rfmapping_viewer.updates import DesktopUpdates


class SettingsValidationError(ValueError):
    """Validation failure associated with one Settings tab."""

    def __init__(self, tab_name: str, message: str):
        super().__init__(message)
        self.tab_name = tab_name


class SettingsWindow(tk.Toplevel):
    """Single native-style settings window shared by all viewer windows."""

    TAB_NAMES = ("General", "RF Map", "Waveform", "Tuning Curve", "Sync", "Paths")
    TAB_SYMBOLS = {"General": "gearshape", "RF Map": "square.grid.2x2", "Waveform": "waveform",
                   "Tuning Curve": "scope", "Sync": "arrow.triangle.2.circlepath", "Paths": "folder"}

    def __init__(self, owner: RFMViewer, updates: DesktopUpdates | None = None):
        self.owner = owner
        self.updates = updates
        self._app_root = owner._app_root
        super().__init__(self._app_root)
        self.title("Settings")
        height = 720
        if getattr(self._app_root, "_rfm_settings_tab", "General") == "General":
            height = 460 if self.tk.call("tk", "windowingsystem") == "aqua" else 480
            if updates and updates.package:
                height += 80
        self.geometry(f"720x{height}")
        self.minsize(720, 430)
        self.transient(owner.winfo_toplevel())
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._create_variables(owner._app_root._rfm_settings)
        self._build()
        self._select_remembered_tab()
        self._sync_dependent_controls()
        owner._bind_unit_filter_shortcut(self)

    def transient(self, master: tk.Misc | None = None) -> str | None:
        """Normalize Tk's queried window object to its stable path string."""

        result = super().transient(master)
        if master is None and result:
            return str(result)
        return result

    def _create_variables(self, settings: ViewerSettings) -> None:
        self.sync_field_vars = {
            key: tk.BooleanVar(self, value=key in settings.sync_fields)
            for section in WINDOW_SYNC_OPTIONS.values() for key, _, _ in section
        }
        self.open_files_in_tabs_var = tk.BooleanVar(self, value=settings.open_files_in_tabs)
        self.rf_result_layout_pattern_var = tk.StringVar(self, value=settings.rf_result_layout_pattern)
        self.rf_result_path_preview_var = tk.StringVar()
        self.show_tuning_curve_var = tk.BooleanVar(self, value=settings.show_tuning_curve)
        self.auto_load_tuning_curve_var = tk.BooleanVar(self, value=settings.auto_load_tuning_curve)
        self.tuning_curve_session_var = tk.StringVar(
            self, value=str(settings.tuning_curve_session)
        )
        self.show_waveform_var = tk.BooleanVar(self, value=settings.show_waveform)
        self.show_probe_layout_var = tk.BooleanVar(self, value=settings.show_probe_layout)
        self.auto_load_probe_layout_var = tk.BooleanVar(self, value=settings.auto_load_probe_layout)
        self.show_probe_unit_info_var = tk.BooleanVar(self, value=settings.show_probe_unit_info)
        self.rf_sum_start_var = tk.StringVar(self, value=format_ms(settings.rf_sum_start_ms))
        self.rf_sum_end_var = tk.StringVar(self, value=format_ms(settings.rf_sum_end_ms))
        self.rf_window_mode_var = tk.StringVar(self, value="A − B" if settings.rf_subtract else "Sum")
        self.rf_difference_start_var = tk.StringVar(self, value=format_ms(settings.rf_difference_start_ms))
        self.rf_difference_end_var = tk.StringVar(self, value=format_ms(settings.rf_difference_end_ms))
        self.rf_subtract_start_var = tk.StringVar(self, value=format_ms(settings.rf_subtract_start_ms))
        self.rf_subtract_end_var = tk.StringVar(self, value=format_ms(settings.rf_subtract_end_ms))
        self.rf_filter_units_with_zero_bins_var = tk.BooleanVar(
            self, value=settings.rf_filter_units_with_zero_bins
        )
        self.rf_zero_bin_threshold_var = tk.StringVar(
            self, value=str(settings.rf_zero_bin_threshold)
        )
        self.rf_time_resolution_var = tk.StringVar(self, value=format_ms(settings.rf_time_resolution_ms))
        self.rf_value_mode_var = tk.StringVar(self, value=settings.rf_value_mode)
        self.rf_x_bins_var = tk.StringVar(
            self, value="Native" if settings.rf_x_bins == 0 else str(settings.rf_x_bins)
        )
        self.rf_y_bins_var = tk.StringVar(
            self, value="Native" if settings.rf_y_bins == 0 else str(settings.rf_y_bins)
        )
        self.rf_smooth_radius_var = tk.IntVar(self, value=settings.rf_smooth_radius)
        self.rf_flip_y_var = tk.BooleanVar(self, value=settings.rf_flip_y)
        self.rf_palette_var = tk.StringVar(self, value=settings.rf_palette)
        self.rf_polar_radius_var = tk.StringVar(self, value=settings.rf_polar_radius)
        self.rf_layout_var = tk.StringVar(
            self, value="Polar" if settings.rf_polar_layout else "Rectangle"
        )
        self.rf_rgb_mode_var = tk.BooleanVar(self, value=settings.rf_rgb_mode)
        self.rf_result_overlay_enabled_var = tk.BooleanVar(self, value=settings.rf_result_overlay_enabled)
        self.rf_result_overlay_vars = {
            layer: tk.BooleanVar(self, value=layer in settings.rf_result_overlay_layers)
            for layer in RF_RESULT_OVERLAY_LAYERS
        }
        self.sync_overlay_vars = {
            stimulus: {layer: tk.BooleanVar(self, value=layer in settings.overlay_layers_for(stimulus))
                       for layer in RF_RESULT_OVERLAY_LAYERS}
            for stimulus in ("bar", "square")
        }
        self.rf_result_overlay_style_var = tk.StringVar(self, value=settings.rf_result_overlay_style)
        self.rf_result_overlay_width_var = tk.StringVar(self, value=f"{settings.rf_result_overlay_width:g}")
        self.rf_result_overlay_2d_color_var = tk.StringVar(self, value=settings.rf_result_overlay_2d_color)
        self.rf_result_overlay_1d_color_var = tk.StringVar(self, value=settings.rf_result_overlay_1d_color)
        self.rf_result_overlay_overlap_color_var = tk.StringVar(self, value=settings.rf_result_overlay_overlap_color)
        self.rf_result_overlay_inhibitory_2d_color_var = tk.StringVar(self, value=settings.rf_result_overlay_inhibitory_2d_color)
        self.rf_result_overlay_inhibitory_1d_color_var = tk.StringVar(self, value=settings.rf_result_overlay_inhibitory_1d_color)
        self.rf_result_overlay_inhibitory_overlap_color_var = tk.StringVar(self, value=settings.rf_result_overlay_inhibitory_overlap_color)
        self.default_viewer_tab_var = tk.StringVar(
            self, value=VIEWER_TABS[settings.default_viewer_tab]
        )
        self.visible_tab_vars = {
            key: tk.BooleanVar(self, value=key in settings.visible_tabs)
            for key in VIEWER_TABS
        }
        self.waveform_channel_mode_var = tk.StringVar(
            self, value=WAVEFORM_CHANNEL_MODE_LABELS.get(
                settings.waveform_channel_mode,
                WAVEFORM_CHANNEL_MODE_LABELS["same_x_column"],
            )
        )
        self.tuning_plot_mode_var = tk.StringVar(self, value=settings.tuning_plot_mode)
        self.tuning_layout_var = tk.StringVar(self, value=settings.tuning_layout)
        self.tuning_display_bins_var = tk.StringVar(self, value=str(settings.tuning_display_bins))
        self.tuning_smoothing_var = tk.BooleanVar(self, value=settings.tuning_smoothing)
        self.tuning_compare_scale_var = tk.BooleanVar(self, value=settings.tuning_compare_scale)
        self.tuning_smooth_sigma_var = tk.StringVar(
            self, value=f"{settings.tuning_smooth_sigma * 360.0 / DEFAULT_HD_DISPLAY_BINS:g}"
        )
        self.error_var = tk.StringVar(self, value="")
        self._tab_error_vars = {
            name: tk.StringVar(self, value="") for name in self.TAB_NAMES
        }

    def _build(self) -> None:
        self._aqua = apply_macos_window_style(self)
        self.chrome = configure_workspace_styles(self)
        self.configure(background=self.chrome.background)
        style = ttk.Style(self)
        # Retain each platform's notebook tabs; draw the form and margins on
        # one surface without Aqua's recessed Notebook.client group box.
        self._notebook_style = "Settings.MacWindow.TNotebook" if self._aqua else "Settings.RFWorkspace.TNotebook"
        style.layout(self._notebook_style, [("RFWorkspace.fill", {"sticky": "nswe"})])
        style.configure(self._notebook_style, background=self.chrome.background, relief="flat",
                        borderwidth=0, padding=0, tabmargins=(0, 0, 0, 9))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        outer = ttk.Frame(self, padding=(20, 14, 20, 14) if self._aqua else (20, 18, 20, 16),
                          style=self.chrome.surface)
        outer.grid(row=0, column=0, sticky="nsew")
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)

        self.notebook = ttk.Notebook(outer, style=self._notebook_style)
        self.notebook.grid(row=0, column=0, sticky="nsew")
        self.notebook.enable_traversal()
        self._tab_name_by_widget: dict[str, str] = {}
        self._tab_widget_by_name: dict[str, str] = {}
        self._tab_canvases: dict[str, tk.Canvas] = {}
        general = self._new_tab("General")
        rf_map = self._new_tab("RF Map")
        waveform = self._new_tab("Waveform")
        tuning = self._new_tab("Tuning Curve")
        sync = self._new_tab("Sync")
        paths = self._new_tab("Paths")
        self._build_general_tab(general)
        self._build_rf_tab(rf_map)
        self._build_waveform_tab(waveform)
        self._build_tuning_tab(tuning)
        self._build_sync_tab(sync)
        self._build_paths_tab(paths)
        for tab in (general, rf_map, waveform, tuning, sync, paths):
            self._style_form(tab)
        self.notebook.bind("<<NotebookTabChanged>>", self._remember_selected_tab)
        self._install_form_scrolling()
        self.bind("<FocusIn>", self._reveal_form_control, add="+")

        footer = ttk.Frame(outer, style=self.chrome.surface)
        footer.grid(row=1, column=0, sticky="ew", pady=(16, 0))
        footer.columnconfigure(0, weight=1)
        ttk.Label(
            footer,
            textvariable=self.error_var,
            foreground="#b42318",
            style=self.chrome.caption,
            wraplength=280,
            justify="left",
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(footer, text="Cancel", style=self.chrome.button, command=self._close).grid(
            row=0, column=1, padx=(12, 8)
        )
        ttk.Button(footer, text="Save", style=self.chrome.action, command=self._save, default="active").grid(row=0, column=2)
        bind_action(self, "s", self._save)
        bind_action(self, "w", self._close)
        self.bind("<Escape>", self._close)

        for variable in (
            self.show_tuning_curve_var,
            self.auto_load_tuning_curve_var,
            self.show_waveform_var,
            self.show_probe_layout_var,
            self.rf_filter_units_with_zero_bins_var,
            self.tuning_smoothing_var,
            *self.rf_result_overlay_vars.values(),
        ):
            variable.trace_add("write", lambda *_args: self._sync_dependent_controls())

    def _new_tab(self, name: str) -> ttk.Frame:
        page = ttk.Frame(self.notebook, style=self.chrome.surface)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        canvas = tk.Canvas(page, background=self.chrome.background,
                           highlightthickness=0)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(page, orient="vertical", command=canvas.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        if name == "General":
            # The compact pane usually fits. Keep scrolling available for larger system text.
            def show_scrollbar(first: str, last: str) -> None:
                scrollbar.set(first, last)
                if float(first) <= 0.0 and float(last) >= 1.0:
                    scrollbar.grid_remove()
                else:
                    scrollbar.grid()
            canvas.configure(yscrollcommand=show_scrollbar)
        else:
            canvas.configure(yscrollcommand=scrollbar.set)
        tab = scrollable_form(canvas, self.chrome.surface, padding=(22, 18))
        # Keep forms anchored to the leading edge instead of centering their
        # controls in the available Settings width.
        tab.columnconfigure(0, minsize=210)
        tab.columnconfigure(1, weight=0)
        tab.columnconfigure(2, weight=1)
        self.notebook.add(page, text=name, **symbol_options(self, self.TAB_SYMBOLS[name]))
        self._tab_name_by_widget[str(page)] = name
        self._tab_widget_by_name[name] = str(page)
        self._tab_canvases[str(page)] = canvas
        ttk.Label(
            tab,
            textvariable=self._tab_error_vars[name],
            foreground="#b42318",
            wraplength=500,
            justify="left",
        ).grid(row=99, column=0, columnspan=2, sticky="w", pady=(16, 0))
        return tab

    def _install_form_scrolling(self) -> None:
        # Handle form scrolling before control classes can consume the event
        # or change a closed combobox/spinbox value.
        self._form_scroll_tag = f"RFMSettingsScroll:{self}"
        self._form_scroll_commands = []
        self._form_scroll_sequences = ["<MouseWheel>"]
        if self.tk.call("tk", "windowingsystem") == "x11":
            self._form_scroll_sequences.extend(("<Button-4>", "<Button-5>"))
        for sequence in self._form_scroll_sequences:
            self._form_scroll_commands.append(self.bind_class(self._form_scroll_tag, sequence, self._scroll_form))
        if self.tk.call("info", "commands", "tk::PreciseScrollDeltas"):
            # Tk 9 sends precise trackpad input as TouchpadScroll, not MouseWheel.
            self._form_scroll_sequences.append("<TouchpadScroll>")
            self._form_scroll_commands.append(self.bind_class(
                self._form_scroll_tag, "<TouchpadScroll>",
                lambda event: self._scroll_form(event, precise=True),
            ))
        pending = [self.nametowidget(page) for page in self.notebook.tabs()]
        while pending:
            widget = pending.pop()
            widget.bindtags((self._form_scroll_tag, *widget.bindtags()))
            pending.extend(widget.winfo_children())

    def _scroll_form(self, event: tk.Event, *, precise: bool = False) -> str | None:
        if isinstance(event.widget, ttk.Combobox) and event.widget.instate(["pressed"]):
            return None
        canvas = self._tab_canvases[str(self.notebook.select())]
        if canvas.yview() == (0.0, 1.0):
            return "break"
        if precise:
            scroll_canvas_precise(canvas, event.delta)
        elif event.num in (4, 5):
            units = -1 if event.num == 4 else 1
            canvas.yview_scroll(units, "units")
        else:
            delta = event.delta
            units = -int(delta / 120) if abs(delta) >= 120 else -int(delta)
            canvas.yview_scroll(units, "units")
        return "break"

    def _reveal_form_control(self, event: tk.Event) -> None:
        if not isinstance(event.widget, (ttk.Entry, ttk.Combobox, ttk.Spinbox, ttk.Checkbutton,
                                         ttk.Radiobutton, ttk.Menubutton)):
            return
        canvas = self._tab_canvases[str(self.notebook.select())]
        if not str(event.widget).startswith(f"{canvas}."):
            return
        top = event.widget.winfo_rooty() - canvas.winfo_rooty()
        bottom = top + event.widget.winfo_height()
        overflow = min(top - 10, 0) or max(bottom - canvas.winfo_height() + 10, 0)
        if overflow:
            extent = canvas.bbox("all")[3]
            canvas.yview_moveto((canvas.canvasy(0) + overflow) / extent)

    def _section_label(self, parent: ttk.Frame, text: str, row: int) -> None:
        ttk.Label(parent, text=text, style=self.chrome.heading).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(18 if row else 0, 9),
        )

    def _style_form(self, parent: tk.Misc) -> None:
        roles = (
            (ttk.Label, self.chrome.label),
            (ttk.Checkbutton, self.chrome.check),
            (ttk.Combobox, self.chrome.combo),
            (ttk.Spinbox, self.chrome.spin),
            (ttk.Entry, self.chrome.entry),
            (ttk.Button, self.chrome.button),
        )
        for widget in parent.winfo_children():
            if isinstance(widget, ttk.Frame):
                widget.configure(style=self.chrome.surface)
                self._style_form(widget)
            elif isinstance(widget, ttk.Widget) and not widget.cget("style"):
                for widget_type, role in roles:
                    if isinstance(widget, widget_type):
                        widget.configure(style=role)
                        break

    def _build_sync_tab(self, tab: ttk.Frame) -> None:
        ttk.Label(tab, text="Choose what to share between synced documents.").grid(
            row=0, column=0, columnspan=2, sticky="w")
        self._section_label(tab, "RF overlay layers by stimulus", 1)
        layers = ttk.Frame(tab)
        layers.grid(row=2, column=0, columnspan=2, sticky="w")
        for row, (stimulus, checks) in enumerate(self.sync_overlay_vars.items()):
            ttk.Label(layers, text=stimulus.title()).grid(row=row, column=0, sticky="w", padx=(0, 12))
            for column, (layer, variable) in enumerate(checks.items(), start=1):
                polarity, dimension = layer.split("_")
                ttk.Checkbutton(layers, text=f"{polarity.title()} {dimension.upper()}", variable=variable).grid(
                    row=row, column=column, sticky="w", padx=(0, 10), pady=2)
        row = 3
        for title, options in WINDOW_SYNC_OPTIONS.items():
            self._section_label(tab, title, row)
            for index, (key, label, _) in enumerate(options):
                ttk.Checkbutton(tab, text=label, variable=self.sync_field_vars[key]).grid(
                    row=row + 1 + index // 2, column=index % 2, sticky="w", padx=(0, 16), pady=2)
            row += 1 + (len(options) + 1) // 2

    def _build_paths_tab(self, tab: ttk.Frame) -> None:
        self._section_label(tab, "Saved RF result paths", 0)
        ttk.Label(
            tab, text="Match the entire parent-folder/filename with a Python regex. Omit the extension.",
            wraplength=590, justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))
        self.rf_result_layout_pattern_entry = ttk.Entry(
            tab, textvariable=self.rf_result_layout_pattern_var, width=65,
        )
        self.rf_result_layout_pattern_entry.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Button(
            tab, text="Restore default rule",
            command=lambda: self.rf_result_layout_pattern_var.set(DEFAULT_RF_RESULT_LAYOUT_PATTERN),
        ).grid(row=3, column=0, columnspan=2, sticky="w", pady=12)
        ttk.Label(
            tab, text="Matches use shared result filenames. Other files use names based on the RF file.",
            wraplength=590, justify="left",
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(0, 16))
        self._section_label(tab, "Preview", 5)
        ttk.Label(
            tab, textvariable=self.rf_result_path_preview_var, wraplength=590, justify="left",
        ).grid(row=6, column=0, columnspan=2, sticky="w")
        self.rf_result_layout_pattern_var.trace_add("write", self._preview_result_paths)
        self._preview_result_paths()

    def _preview_result_paths(self, *_args) -> None:
        active = self.owner._active_viewer()
        source = getattr(active, "document_path", None)
        example = source is None
        source = Path("regular/regular_261019_1.rfmap") if example else Path(source)
        try:
            pattern = validate_rf_result_layout_pattern(self.rf_result_layout_pattern_var.get())
            names = [rf_result_path(source, dimension=dimension, rf_type=polarity,
                                    layout_pattern=pattern).name
                     for polarity in ("excitatory", "inhibitory") for dimension in ("2d", "1d")]
            label = "Example" if example else "Current document"
            preview = f"{label}: {source.parent.name}/{source.stem}\n\n" + "\n".join(names)
        except ValueError as exc:
            preview = str(exc)
        self.rf_result_path_preview_var.set(preview)

    def _build_general_tab(self, tab: ttk.Frame) -> None:
        # A fixed label column keeps related controls aligned across sections.
        tab.columnconfigure(0, minsize=180)
        tab.columnconfigure(1, weight=1)
        tab.columnconfigure(2, weight=0)

        ttk.Label(tab, text="Documents", style=self.chrome.heading).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10),
        )
        ttk.Label(tab, text="Open RF maps in").grid(row=1, column=0, sticky="w")
        # Aqua draws adjacent notebook tabs with the native segmented-control
        # appearance. The pages themselves are empty and reserve one pixel.
        style = ttk.Style(self)
        mode_style = "OpeningMode.TNotebook" if self._aqua else "OpeningMode.RFWorkspace.TNotebook"
        style.layout(mode_style, [("RFWorkspace.fill", {"sticky": "nswe"})])
        style.configure(mode_style, background=self.chrome.background, relief="flat", borderwidth=0,
                        padding=0, tabmargins=0, tabposition="nw", mintabwidth=76)
        style.configure(mode_style + ".Tab", width=8, anchor="center", padding=(6, 3))
        mode = self.open_mode_selector = ttk.Notebook(tab, style=mode_style, height=1, takefocus=True)
        for label in ("Window", "Tab"):
            mode.add(ttk.Frame(mode, style=self.chrome.surface), text=label)
        mode.grid(row=1, column=1, sticky="w")
        mode.select(int(self.open_files_in_tabs_var.get()))
        mode.bind("<<NotebookTabChanged>>", lambda _event: self.open_files_in_tabs_var.set(mode.index("current")))
        self.open_files_in_tabs_var.trace_add("write", lambda *_: mode.select(int(self.open_files_in_tabs_var.get())))

        ttk.Label(tab, text="Initial view").grid(row=2, column=0, sticky="w", pady=(10, 0))
        self.initial_view_menu = ttk.Menubutton(
            tab, textvariable=self.default_viewer_tab_var, width=12, takefocus=True, style=self.chrome.popup,
        )
        views = tk.Menu(self.initial_view_menu, tearoff=False)
        for label in VIEWER_TABS.values():
            views.add_radiobutton(label=label, value=label, variable=self.default_viewer_tab_var)
        self.initial_view_menu.configure(menu=views)
        self.initial_view_menu.grid(row=2, column=1, sticky="w", pady=(10, 0))

        ttk.Label(tab, text="Visible views").grid(row=3, column=0, sticky="nw", pady=(13, 0))
        visible = ttk.Frame(tab)
        visible.grid(row=3, column=1, sticky="w", pady=(10, 0))
        for index, (key, title) in enumerate(VIEWER_TABS.items()):
            ttk.Checkbutton(visible, text=title, variable=self.visible_tab_vars[key]).grid(
                row=index // 2, column=index % 2, sticky="w", padx=(0, 18), pady=2,
            )

        ttk.Label(tab, text="Companion panels", style=self.chrome.heading).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(26, 10),
        )
        ttk.Checkbutton(tab, text="HD tuning curve", variable=self.show_tuning_curve_var).grid(
            row=5, column=0, sticky="w", pady=3,
        )
        self.auto_tuning_check = ttk.Checkbutton(
            tab, text="Load automatically", variable=self.auto_load_tuning_curve_var,
        )
        self.auto_tuning_check.grid(row=5, column=1, sticky="w", pady=3)
        ttk.Checkbutton(tab, text="Probe layout", variable=self.show_probe_layout_var).grid(
            row=6, column=0, sticky="w", pady=3,
        )
        self.auto_probe_check = ttk.Checkbutton(
            tab, text="Load automatically", variable=self.auto_load_probe_layout_var,
        )
        self.auto_probe_check.grid(row=6, column=1, sticky="w", pady=3)
        self.probe_unit_info_check = ttk.Checkbutton(
            tab, text="Show unit info on hover", variable=self.show_probe_unit_info_var,
        )
        self.probe_unit_info_check.grid(row=7, column=1, sticky="w", pady=(1, 3))

        updates = self.updates
        if updates is not None and updates.package:
            ttk.Label(tab, text="Software updates", style=self.chrome.heading).grid(
                row=8, column=0, columnspan=2, sticky="w", pady=(26, 10),
            )
            ttk.Checkbutton(tab, text="Auto Update", variable=updates.enabled, command=updates.toggle).grid(
                row=9, column=0, sticky="w",
            )
            ttk.Button(tab, textvariable=updates.check_label, command=lambda: updates.check(manual=True)).grid(
                row=9, column=1, sticky="w",
            )

    def _labeled_entry(
        self,
        tab: ttk.Frame,
        row: int,
        label: str,
        variable: tk.Variable,
        *,
        width: int = 12,
    ) -> ttk.Entry:
        ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", pady=5)
        entry = ttk.Entry(tab, textvariable=variable, width=width)
        entry.grid(row=row, column=1, sticky="w", pady=5)
        return entry

    def _labeled_combo(
        self,
        tab: ttk.Frame,
        row: int,
        label: str,
        variable: tk.StringVar,
        values: Sequence[str],
        *,
        width: int = 24,
    ) -> ttk.Combobox:
        ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", pady=5)
        combo = ttk.Combobox(
            tab,
            state="readonly",
            values=tuple(values),
            textvariable=variable,
            width=width,
        )
        combo.grid(row=row, column=1, sticky="w", pady=5)
        return combo

    def _build_rf_tab(self, tab: ttk.Frame) -> None:
        self._section_label(tab, "Timing", 0)
        self._labeled_combo(tab, 1, "Mode", self.rf_window_mode_var, ("Sum", "A − B"), width=12)
        range_frame = ttk.Frame(tab)
        range_frame.grid(row=2, column=1, sticky="w", pady=5)
        ttk.Label(tab, text="Sum (ms)").grid(row=2, column=0, sticky="w", padx=(0, 16), pady=5)
        ttk.Entry(range_frame, textvariable=self.rf_sum_start_var, width=8).grid(row=0, column=0)
        ttk.Label(range_frame, text="to").grid(row=0, column=1, padx=6)
        ttk.Entry(range_frame, textvariable=self.rf_sum_end_var, width=8).grid(row=0, column=2)
        ttk.Label(tab, text="A − B (ms)").grid(row=3, column=0, sticky="w", padx=(0, 16), pady=5)
        difference_frame = ttk.Frame(tab)
        difference_frame.grid(row=3, column=1, sticky="w", pady=5)
        for column, item in enumerate((
            "(", self.rf_difference_start_var, "–", self.rf_difference_end_var,
            ") − (", self.rf_subtract_start_var, "–", self.rf_subtract_end_var, ")",
        )):
            if isinstance(item, tk.StringVar):
                ttk.Entry(difference_frame, textvariable=item, width=6).grid(row=0, column=column)
            else:
                ttk.Label(difference_frame, text=item).grid(row=0, column=column, padx=3)
        self._labeled_entry(tab, 4, "Time bin (ms)", self.rf_time_resolution_var)
        self._labeled_combo(tab, 5, "Value", self.rf_value_mode_var, VALUE_MODES)

        self._section_label(tab, "Unit filter", 6)
        ttk.Checkbutton(
            tab,
            text="Hide units with zero-spike bins",
            variable=self.rf_filter_units_with_zero_bins_var,
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(tab, text="Zero bins ≥").grid(
            row=8, column=0, sticky="w", pady=5
        )
        self.rf_zero_bin_threshold_entry = ttk.Entry(
            tab,
            textvariable=self.rf_zero_bin_threshold_var,
            width=12,
        )
        self.rf_zero_bin_threshold_entry.grid(row=8, column=1, sticky="w", pady=5)

        self._section_label(tab, "Spatial display", 9)
        bins_frame = ttk.Frame(tab)
        bins_frame.grid(row=10, column=1, sticky="w", pady=5)
        ttk.Label(tab, text="Display bins").grid(row=10, column=0, sticky="w", pady=5)
        ttk.Label(bins_frame, text="X").grid(row=0, column=0)
        ttk.Entry(bins_frame, textvariable=self.rf_x_bins_var, width=8).grid(row=0, column=1, padx=(4, 12))
        ttk.Label(bins_frame, text="Y").grid(row=0, column=2)
        ttk.Entry(bins_frame, textvariable=self.rf_y_bins_var, width=8).grid(row=0, column=3, padx=(4, 0))

        self._labeled_combo(tab, 11, "Layout", self.rf_layout_var, ("Rectangle", "Polar"))
        self._labeled_combo(tab, 12, "Palette", self.rf_palette_var, PALETTES)
        self._labeled_combo(tab, 13, "Polar radius", self.rf_polar_radius_var, POLAR_RADIUS_MODES)
        ttk.Label(tab, text="RF smoothing radius").grid(row=14, column=0, sticky="w", pady=5)
        ttk.Spinbox(
            tab,
            from_=0,
            to=3,
            increment=1,
            textvariable=self.rf_smooth_radius_var,
            width=10,
        ).grid(row=14, column=1, sticky="w", pady=5)
        toggles = ttk.Frame(tab)
        toggles.grid(row=15, column=1, sticky="w", pady=5)
        ttk.Checkbutton(toggles, text="Flip Y", variable=self.rf_flip_y_var).grid(row=0, column=0, padx=(0, 18))
        ttk.Checkbutton(toggles, text="RGB composite", variable=self.rf_rgb_mode_var).grid(row=0, column=1)

        self._section_label(tab, "Saved RF overlay", 16)
        ttk.Checkbutton(tab, text="Enabled", variable=self.rf_result_overlay_enabled_var).grid(
            row=18, column=0, sticky="w", pady=5,
        )
        ttk.Label(tab, text="Show").grid(row=17, column=0, sticky="w", pady=5)
        layers = ttk.Frame(tab)
        layers.grid(row=17, column=1, sticky="w", pady=5)
        for index, (layer, variable) in enumerate(self.rf_result_overlay_vars.items()):
            polarity, dimension = layer.split("_")
            ttk.Checkbutton(layers, text=f"{polarity.title()} {dimension.upper()}", variable=variable).grid(
                row=index // 2, column=index % 2, sticky="w", padx=(0, 12), pady=2,
            )
        ttk.Label(tab, text="Inhibitory borders are dashed.").grid(row=18, column=1, sticky="w", pady=5)
        self._labeled_combo(tab, 19, "Border style", self.rf_result_overlay_style_var, RF_RESULT_OVERLAY_STYLES)
        self.rf_result_overlay_width_entry = self._labeled_entry(
            tab, 20, "Border width (px)", self.rf_result_overlay_width_var,
        )
        self._overlay_color_controls = []
        for row, label, variable in (
            (21, "Excitatory 2D color", self.rf_result_overlay_2d_color_var),
            (22, "Excitatory 1D color", self.rf_result_overlay_1d_color_var),
            (23, "Excitatory overlap color", self.rf_result_overlay_overlap_color_var),
            (24, "Inhibitory 2D color", self.rf_result_overlay_inhibitory_2d_color_var),
            (25, "Inhibitory 1D color", self.rf_result_overlay_inhibitory_1d_color_var),
            (26, "Inhibitory overlap color", self.rf_result_overlay_inhibitory_overlap_color_var),
        ):
            ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", pady=5)
            color_row = ttk.Frame(tab)
            color_row.grid(row=row, column=1, sticky="w", pady=5)
            entry = ttk.Entry(color_row, textvariable=variable, width=12)
            entry.grid(row=0, column=0, padx=(0, 8))
            chooser = ttk.Button(
                color_row, text="Choose…",
                command=lambda value=variable, title=label: self._choose_overlay_color(value, title),
            )
            chooser.grid(row=0, column=1)
            self._overlay_color_controls.extend((entry, chooser))

    def _choose_overlay_color(self, variable: tk.StringVar, title: str) -> None:
        from tkinter import colorchooser

        _rgb, color = colorchooser.askcolor(
            color=variable.get() if is_hex_color(variable.get()) else None,
            parent=self, title=title,
        )
        if color:
            variable.set(color)

    def _build_waveform_tab(self, tab: ttk.Frame) -> None:
        self._section_label(tab, "Local average waveform", 0)
        ttk.Checkbutton(
            tab,
            text="Show waveform",
            variable=self.show_waveform_var,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.waveform_channel_mode_combo = self._labeled_combo(
            tab,
            3,
            "Nearby channels",
            self.waveform_channel_mode_var,
            tuple(WAVEFORM_CHANNEL_MODE_LABELS.values()),
        )

    def _build_tuning_tab(self, tab: ttk.Frame) -> None:
        self._section_label(tab, "Data source", 0)
        self.tuning_curve_session_entry = self._labeled_entry(
            tab,
            1,
            "Session",
            self.tuning_curve_session_var,
        )

        self._section_label(tab, "Head-direction display", 3)
        self._labeled_combo(
            tab,
            4,
            "Plot style",
            self.tuning_plot_mode_var,
            TUNING_PLOT_MODES,
        )
        self._labeled_combo(
            tab,
            6,
            "Arrangement",
            self.tuning_layout_var,
            TUNING_LAYOUTS,
        )
        self._labeled_entry(tab, 7, "HD bins", self.tuning_display_bins_var)
        ttk.Checkbutton(
            tab,
            text="Shared 0–peak Hz scale",
            variable=self.tuning_compare_scale_var,
        ).grid(row=9, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Checkbutton(
            tab,
            text="Smooth tuning curve",
            variable=self.tuning_smoothing_var,
        ).grid(row=10, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(tab, text="Gaussian σ (degrees)").grid(
            row=11,
            column=0,
            sticky="w",
            pady=5,
        )
        self.tuning_sigma_entry = ttk.Entry(
            tab,
            textvariable=self.tuning_smooth_sigma_var,
            width=12,
        )
        self.tuning_sigma_entry.grid(row=11, column=1, sticky="w", pady=5)

    def _select_remembered_tab(self) -> None:
        remembered = getattr(self._app_root, "_rfm_settings_tab", "General")
        for tab_id in self.notebook.tabs():
            if self._tab_name_by_widget.get(str(tab_id)) == remembered:
                self.notebook.select(tab_id)
                return

    def _remember_selected_tab(self, _event: object | None = None) -> None:
        selected = str(self.notebook.select())
        self._app_root._rfm_settings_tab = self._tab_name_by_widget.get(
            selected, "General"
        )
        self.after_idle(self._refresh_selected_tab_text)

    def _refresh_selected_tab_text(self) -> None:
        """Work around stale controls in initially hidden ttk tabs on macOS Tk."""

        try:
            selected = self.nametowidget(self.notebook.select())
        except (KeyError, tk.TclError):
            return
        pending = list(selected.winfo_children())
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, (ttk.Label, ttk.Checkbutton)):
                try:
                    if not widget.cget("textvariable"):
                        widget.configure(text=widget.cget("text"))
                except tk.TclError:
                    continue
            elif isinstance(widget, (ttk.Entry, ttk.Combobox, ttk.Spinbox)):
                try:
                    # Aqua occasionally leaves a previously hidden field blank
                    # until it receives focus. Re-applying the variable asks the
                    # native theme to paint the current value immediately.
                    variable = widget.cget("textvariable")
                    if variable:
                        widget.configure(textvariable=variable)
                except tk.TclError:
                    continue
        try:
            selected.update_idletasks()
        except tk.TclError:
            pass

    def _clear_tab_errors(self) -> None:
        for name, variable in self._tab_error_vars.items():
            variable.set("")
            tab_id = self._tab_widget_by_name.get(name)
            if tab_id is not None:
                self.notebook.tab(tab_id, text=name)

    def _show_validation_error(self, error: SettingsValidationError) -> None:
        self._clear_tab_errors()
        tab_name = error.tab_name if error.tab_name in self.TAB_NAMES else "General"
        self._tab_error_vars[tab_name].set(str(error))
        tab_id = self._tab_widget_by_name[tab_name]
        self.notebook.tab(tab_id, text=f"{tab_name} •")
        self.notebook.select(tab_id)
        self.after_idle(lambda: self._tab_canvases[tab_id].yview_moveto(1.0))

    def _sync_dependent_controls(self) -> None:
        self.auto_tuning_check.state(
            ["!disabled"] if self.show_tuning_curve_var.get() else ["disabled"]
        )
        self.tuning_curve_session_entry.state(
            ["!disabled"]
            if self.show_tuning_curve_var.get()
            and self.auto_load_tuning_curve_var.get()
            else ["disabled"]
        )
        self.auto_probe_check.state(
            ["!disabled"] if self.show_probe_layout_var.get() else ["disabled"]
        )
        self.probe_unit_info_check.state(
            ["!disabled"] if self.show_probe_layout_var.get() else ["disabled"]
        )
        self.waveform_channel_mode_combo.state(
            ["!disabled"] if self.show_waveform_var.get() else ["disabled"]
        )
        self.rf_zero_bin_threshold_entry.state(
            ["!disabled"]
            if self.rf_filter_units_with_zero_bins_var.get()
            else ["disabled"]
        )
        self.tuning_sigma_entry.state(
            ["!disabled"] if self.tuning_smoothing_var.get() else ["disabled"]
        )
        overlay_state = ["!disabled"] if any(variable.get() for variable in self.rf_result_overlay_vars.values()) else ["disabled"]
        for widget in (
            self.rf_result_overlay_width_entry,
            *self._overlay_color_controls,
        ):
            widget.state(overlay_state)

    @staticmethod
    def _positive_float(raw: str, label: str) -> float:
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"{label} must be a number.") from exc
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError(f"{label} must be positive and finite.")
        return value

    @staticmethod
    def _native_or_positive_int(raw: str, label: str) -> int:
        cleaned = raw.strip()
        if cleaned.casefold() in {"native", "auto"}:
            return 0
        try:
            value = int(cleaned)
        except ValueError as exc:
            raise ValueError(f"{label} must be “Native” or a positive integer.") from exc
        if value <= 0:
            raise ValueError(f"{label} must be “Native” or a positive integer.")
        return value

    def _validated_settings(self) -> ViewerSettings:
        try:
            start_ms = float(self.rf_sum_start_var.get())
            end_ms = float(self.rf_sum_end_var.get())
        except ValueError as exc:
            raise SettingsValidationError(
                "RF Map", "RF sum range must contain two numbers."
            ) from exc
        if not math.isfinite(start_ms) or not math.isfinite(end_ms) or start_ms >= end_ms:
            raise SettingsValidationError(
                "RF Map", "RF sum range must be finite and start before end."
            )
        difference_ranges: dict[str, float] = {}
        for prefix, label, start_var, end_var in (
            ("rf_difference", "Window A", self.rf_difference_start_var, self.rf_difference_end_var),
            ("rf_subtract", "Window B", self.rf_subtract_start_var, self.rf_subtract_end_var),
        ):
            try:
                first, last = float(start_var.get()), float(end_var.get())
            except ValueError as exc:
                raise SettingsValidationError("RF Map", f"{label} must contain two numbers.") from exc
            if not math.isfinite(first) or not math.isfinite(last) or first >= last:
                raise SettingsValidationError("RF Map", f"{label} must be finite and start before end.")
            difference_ranges.update({f"{prefix}_start_ms": first, f"{prefix}_end_ms": last})
        if self.rf_window_mode_var.get() not in ("Sum", "A − B"):
            raise SettingsValidationError("RF Map", "Choose Sum or A − B for the default RF mode.")
        try:
            time_resolution = self._positive_float(
                self.rf_time_resolution_var.get(), "Time resolution"
            )
            x_bins = self._native_or_positive_int(self.rf_x_bins_var.get(), "X bins")
            y_bins = self._native_or_positive_int(self.rf_y_bins_var.get(), "Y bins")
            smooth_radius = max(0, min(3, int(self.rf_smooth_radius_var.get())))
            overlay_width = self._positive_float(self.rf_result_overlay_width_var.get(), "Overlay border width")
        except (tk.TclError, ValueError) as exc:
            raise SettingsValidationError("RF Map", str(exc)) from exc
        try:
            zero_bin_threshold = int(self.rf_zero_bin_threshold_var.get().strip())
        except ValueError as exc:
            raise SettingsValidationError(
                "RF Map", "Zero-bin threshold must be a positive integer."
            ) from exc
        if zero_bin_threshold <= 0:
            raise SettingsValidationError(
                "RF Map", "Zero-bin threshold must be a positive integer."
            )
        data = getattr(self.owner._active_viewer(), "data", None)
        if data is not None and zero_bin_threshold > data.spatial_bin_count:
            raise SettingsValidationError(
                "RF Map",
                f"Zero-bin threshold is too large; max is {data.spatial_bin_count}.",
            )

        value_mode = self.rf_value_mode_var.get()
        palette = self.rf_palette_var.get()
        polar_radius = self.rf_polar_radius_var.get()
        layout = self.rf_layout_var.get()
        overlay_layers = tuple(layer for layer, variable in self.rf_result_overlay_vars.items() if variable.get())
        overlay_colors = {}
        for name, label, variable in (
            ("rf_result_overlay_2d_color", "2D color", self.rf_result_overlay_2d_color_var),
            ("rf_result_overlay_1d_color", "1D color", self.rf_result_overlay_1d_color_var),
            ("rf_result_overlay_overlap_color", "Overlap color", self.rf_result_overlay_overlap_color_var),
            ("rf_result_overlay_inhibitory_2d_color", "Inhibitory 2D color", self.rf_result_overlay_inhibitory_2d_color_var),
            ("rf_result_overlay_inhibitory_1d_color", "Inhibitory 1D color", self.rf_result_overlay_inhibitory_1d_color_var),
            ("rf_result_overlay_inhibitory_overlap_color", "Inhibitory overlap color", self.rf_result_overlay_inhibitory_overlap_color_var),
        ):
            color = variable.get().strip()
            if not is_hex_color(color):
                raise SettingsValidationError("RF Map", f"{label} must use a #RRGGBB hex color.")
            overlay_colors[name] = color.lower()
        tab_keys = {label: key for key, label in VIEWER_TABS.items()}
        initial_tab = self.default_viewer_tab_var.get()
        visible_tabs = tuple(
            key for key, variable in self.visible_tab_vars.items() if variable.get()
        )
        if not visible_tabs:
            raise SettingsValidationError("General", "Keep at least one tab visible.")
        waveform_channel_mode = WAVEFORM_CHANNEL_MODE_BY_LABEL.get(
            self.waveform_channel_mode_var.get()
        )
        if value_mode not in VALUE_MODES:
            raise SettingsValidationError("RF Map", "Choose a supported RF value mode.")
        if palette not in PALETTES:
            raise SettingsValidationError("RF Map", "Choose a supported RF palette.")
        if polar_radius not in POLAR_RADIUS_MODES:
            raise SettingsValidationError("RF Map", "Choose a supported polar-radius mode.")
        if layout not in {"Rectangle", "Polar"}:
            raise SettingsValidationError("RF Map", "Choose Rectangle or Polar layout.")
        if initial_tab not in tab_keys:
            raise SettingsValidationError("General", "Choose a supported initial tab.")
        initial_tab_key = tab_keys[initial_tab]
        if initial_tab_key not in visible_tabs:
            initial_tab_key = visible_tabs[0]
            self.default_viewer_tab_var.set(VIEWER_TABS[initial_tab_key])
        if waveform_channel_mode is None:
            raise SettingsValidationError(
                "Waveform", "Choose Same x column or Same shank."
            )

        try:
            tuning_curve_session = int(self.tuning_curve_session_var.get().strip())
        except ValueError as exc:
            raise SettingsValidationError(
                "Tuning Curve",
                "Tuning Curve Session must be a positive integer.",
            ) from exc
        if tuning_curve_session <= 0:
            raise SettingsValidationError(
                "Tuning Curve",
                "Tuning Curve Session must be a positive integer.",
            )

        smoothing = bool(self.tuning_smoothing_var.get())
        try:
            sigma_degrees = self._positive_float(
                self.tuning_smooth_sigma_var.get(), "Tuning smoothing sigma"
            )
            sigma = sigma_degrees * DEFAULT_HD_DISPLAY_BINS / 360.0
        except ValueError as exc:
            if smoothing:
                raise SettingsValidationError("Tuning Curve", str(exc)) from exc
            current = getattr(self._app_root, "_rfm_settings", ViewerSettings())
            sigma = float(current.tuning_smooth_sigma)
            if not math.isfinite(sigma) or sigma <= 0.0:
                sigma = ViewerSettings().tuning_smooth_sigma
            self.tuning_smooth_sigma_var.set(
                f"{sigma * 360.0 / DEFAULT_HD_DISPLAY_BINS:g}"
            )
        try:
            raw_hd_bins = int(self.tuning_display_bins_var.get().strip())
        except ValueError as exc:
            raise SettingsValidationError(
                "Tuning Curve", "Displayed HD bins must be an integer."
            ) from exc
        if raw_hd_bins <= 0:
            raise SettingsValidationError(
                "Tuning Curve", "Displayed HD bins must be a positive integer."
            )
        hd_bins = normalize_hd_bin_count(raw_hd_bins)
        self.tuning_display_bins_var.set(str(hd_bins))
        tuning_mode = self.tuning_plot_mode_var.get()
        if tuning_mode not in TUNING_PLOT_MODES:
            raise SettingsValidationError(
                "Tuning Curve", "Choose Auto, Polar, or Line plot style."
            )
        tuning_layout = self.tuning_layout_var.get()
        if tuning_layout not in TUNING_LAYOUTS:
            raise SettingsValidationError(
                "Tuning Curve", "Choose Side by side or Stacked arrangement."
            )
        try:
            result_layout_pattern = validate_rf_result_layout_pattern(
                self.rf_result_layout_pattern_var.get()
            )
        except ValueError as exc:
            raise SettingsValidationError("Paths", str(exc)) from exc
        return ViewerSettings(
            sync_fields=tuple(sorted(key for key, var in self.sync_field_vars.items() if var.get())),
            sync_overlay_layers=SyncOverlayLayers(**{
                stimulus: tuple(layer for layer, var in checks.items() if var.get())
                for stimulus, checks in self.sync_overlay_vars.items()
            }),
            open_files_in_tabs=bool(self.open_files_in_tabs_var.get()),
            auto_update=self._app_root._rfm_settings.auto_update,
            show_tuning_curve=bool(self.show_tuning_curve_var.get()),
            auto_load_tuning_curve=bool(self.auto_load_tuning_curve_var.get()),
            tuning_curve_session=tuning_curve_session,
            show_waveform=bool(self.show_waveform_var.get()),
            show_probe_layout=bool(self.show_probe_layout_var.get()),
            auto_load_probe_layout=bool(self.auto_load_probe_layout_var.get()),
            show_probe_unit_info=bool(self.show_probe_unit_info_var.get()),
            rf_result_layout_pattern=result_layout_pattern,
            rf_sum_start_ms=start_ms,
            rf_sum_end_ms=end_ms,
            rf_subtract=self.rf_window_mode_var.get() == "A − B",
            **difference_ranges,
            rf_filter_units_with_zero_bins=bool(
                self.rf_filter_units_with_zero_bins_var.get()
            ),
            rf_zero_bin_threshold=zero_bin_threshold,
            rf_time_resolution_ms=time_resolution,
            rf_value_mode=value_mode,
            rf_x_bins=x_bins,
            rf_y_bins=y_bins,
            rf_smooth_radius=smooth_radius,
            rf_flip_y=bool(self.rf_flip_y_var.get()),
            rf_palette=palette,
            rf_polar_radius=polar_radius,
            rf_polar_layout=layout == "Polar",
            rf_rgb_mode=bool(self.rf_rgb_mode_var.get()),
            rf_result_overlay_enabled=bool(self.rf_result_overlay_enabled_var.get()),
            rf_result_overlay_layers=overlay_layers,
            rf_result_overlay_style=self.rf_result_overlay_style_var.get(),
            rf_result_overlay_width=overlay_width,
            **overlay_colors,
            default_viewer_tab=initial_tab_key,
            visible_tabs=visible_tabs,
            waveform_channel_mode=waveform_channel_mode,
            tuning_plot_mode=tuning_mode,
            tuning_layout=tuning_layout,
            tuning_display_bins=hd_bins,
            tuning_smoothing=smoothing,
            tuning_smooth_sigma=sigma,
            tuning_compare_scale=bool(self.tuning_compare_scale_var.get()),
        )

    def _commit(self, *, close: bool) -> None:
        self.error_var.set("")
        self._clear_tab_errors()
        try:
            settings = self._validated_settings()
        except SettingsValidationError as exc:
            self._show_validation_error(exc)
            return
        except (KeyError, tk.TclError, ValueError) as exc:
            selected = self._tab_name_by_widget.get(
                str(self.notebook.select()), "General"
            )
            self._show_validation_error(SettingsValidationError(selected, str(exc)))
            return
        active = self.owner._active_viewer()
        if not active._viewer_ready and active._startup_chooser_frame is None:
            self.error_var.set("The viewer is still opening. Try again when it is ready.")
            return
        if not active._apply_viewer_settings(settings, persist=True, broadcast=True):
            self.error_var.set("Settings could not be saved.")
            return
        self.error_var.set("")
        if close:
            self._close()

    def _save(self, _event=None) -> str:
        self._commit(close=True)
        return "break"

    def _close(self, _event=None) -> str:
        try:
            self.destroy()
        except tk.TclError:
            pass
        return "break"

    def destroy(self) -> None:
        for sequence in self._form_scroll_sequences:
            self.unbind_class(self._form_scroll_tag, sequence)
        for command in self._form_scroll_commands:
            self._root().deletecommand(command)
        self._form_scroll_commands.clear()
        if getattr(self._app_root, "_rfm_settings_window", None) is self:
            self._app_root._rfm_settings_window = None
        super().destroy()
