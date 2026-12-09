#!/usr/bin/env python3
"""Native Python/Tk RF viewer and command-line entry point."""

from __future__ import annotations

import argparse
import csv
import json
import math
import multiprocessing
import os
import queue
import sys
import threading
import traceback
import webbrowser
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Callable, Mapping, Sequence
from weakref import WeakSet
import numpy as np
from rfmapping_viewer.adn_selection import adn_selection_path, load_adn_units, remembered_roi, remember_roi
from rfmapping_viewer.addons import AddonStore
from rfmapping_viewer.addon_api import AddonRuntime, WorkspaceDocument
from rfmapping_viewer.addon_document import document_snapshot
from rfmapping_viewer.addons_window import AddonsWindow
from rfmapping_viewer.document_tabs import GROUP_COLORS, DocumentWindow, TabGroup
from rfmapping_viewer.inspector import RFInspector
from rfmapping_viewer.figure_export import (
    ExportPage,
    ExportPlan,
    FigureFormat,
    PlotKind,
    PlotSpec,
    export_figures,
)

from rfmapping_viewer.companions import (
    ProbeGeometry,
    ProbeUnitPosition,
    SpatialRegion,
    TuningCurveData,
    center_tuning_curve_on_zero,
    discover_probe_geometry,
    discover_probe_geometry_paths,
    discover_tuning_curve_path,
    head_direction_unit_vector,
    load_probe_geometry,
    probe_name_for_json,
    processed_tuning_curve,
    tuning_rate_peak,
)
from rfmapping_viewer.constants import (
    APP_DISPLAY_VERSION,
    APP_EDITION,
    APP_VERSION,
    ASYNC_DOCUMENT_LOAD_BYTES,
    AxisGroup,
    CellRef,
    DEFAULT_HD_DISPLAY_BINS,
    DEFAULT_HD_SMOOTH_SIGMA,
    DEFAULT_TUNING_CURVE_SESSION,
    HD_RAW_BIN_COUNT,
    INNER_BLANK_ROWS,
    PAIR_SYNC_ALL_FIELDS,
    PALETTES,
    POLAR_PAD_ROWS,
    POLAR_RADIUS_MODES,
    PROBE_POSITION_FILETYPES,
    RF_DOCUMENT_FILETYPES,
    SINGLETON_Y_REFERENCE_COLUMNS,
    SINGLETON_Y_REFERENCE_ROWS,
    STARTUP_EVENT_WAIT_MS,
    TUNING_CURVE_FILETYPES,
    TUNING_PLOT_MODES,
    VALUE_MODES,
    VALUE_MODE_COUNT,
    VALUE_MODE_RATE,
    VIEWER_TABS,
    WAVEFORM_CHANNEL_MODE_LABELS,
    _RECORDING_SESSION_RE,
)
from rfmapping_viewer.spatial_geometry import angular_column
from rfmapping_viewer.display import (
    PreparedSpatialMatrix,
    _nullable_array_list,
    axis_groups_for_target,
    delay_color,
    display_group_index_for_source_bin,
    format_ms,
    format_pos,
    format_response_value,
    hex_color,
    matrix_atlas_ppm_data,
    nonnegative_response_range,
    palette_color,
    palette_response_range,
    physical_time_groups,
    polar_matrix_atlas_ppm_data,
    polar_ring_span,
    reduce_matrix_xy,
    rgb_response_color,
    smooth_matrix,
    spatial_grid_dimensions,
    subtract_response_matrices,
    timeline_bin_index,
    timeline_chart_points,
    timeline_position_fraction,
    timeline_response_high,
    timeline_scroll_offset,
    timeline_scroll_progress,
    value_mode_slug,
    value_mode_suffix,
    value_mode_unit,
    waveform_color,
)
from rfmapping_viewer.export_inputs import (
    FrozenFileIdentity,
    _active_export_jobs,
    _atomic_write_csv,
    _shutdown_export_executor,
)
from rfmapping_viewer.figure_composer import FigureExportWindow
from rfmapping_viewer.paths import (
    _resolve_existing_file,
    discover_json_files,
    document_kind,
    safe_mtime,
    startup_file_dialog_directory,
    support_documentation_path,
)
from rfmapping_viewer.rf_dataset import is_indexed_rfmap
from rfmapping_viewer.rf_model import RFMappingData
from rfmapping_viewer.rf_result_overlay import draw_rf_contours
from rfmapping_viewer.document_reload import ReloadRequest, reload_document
from rfmapping_viewer.rf_results_view import RFResultsPane
from rfmapping_viewer.recent_documents import (
    clear_recent_documents,
    list_recent_documents,
    record_recent_document,
)
from rfmapping_viewer.settings import (
    RF_RESULT_OVERLAY_LAYERS,
    ViewerSettings,
    load_viewer_settings,
    normalize_hd_bin_count,
    save_viewer_settings,
    viewer_settings_path,
)
from rfmapping_viewer.settings_window import SettingsWindow
from rfmapping_viewer.document_style import configure_document_style, document_icons
from rfmapping_viewer.macos_style import configure_workspace_styles, symbol_options
from rfmapping_viewer.keyboard import bind_action, command_modifier_mask
from rfmapping_viewer.updates import DesktopUpdates
from rfmapping_viewer.tk_support import (
    TK_AVAILABLE,
    allow_macos_fullscreen_resize,
    draw_unit_tooltip,
    filedialog,
    messagebox,
    scroll_canvas_precise,
    set_macos_welcome_chrome,
    tk,
    ttk,
)
from rfmapping_viewer.viewer_state import ViewerSyncState, WaveformLoadResult


class ViewerApplication:
    """Own application actions independently of any document window."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self._recent_menus: WeakSet[tk.Menu] = WeakSet()
        self.closing_all = False
        self.tab_membership = {}
        self._next_group_number = 1
        self._refresh_actions_after = None
        self.addons = AddonStore(root._rfm_settings_path.parent / "addons")
        self.addon_runtime = AddonRuntime(self, self.active_addon_document, self.refresh_file_labels)
        self.addons_window = None
        self._watched_utilities = {}
        self.utility_source = None
        self.updates = DesktopUpdates(root, lambda: self.quit(relaunch_update=True), self.quit_if_no_windows)
        for keysym in ("o", "O"):
            root.bind_all(f"<Control-{keysym}>", self.open_json)
        root.bind_all("<Control-comma>", self.show_settings)
        if sys.platform == "darwin":
            for keysym in ("o", "O"):
                root.bind_all(f"<Command-{keysym}>", self.open_json)
            root.bind_all("<Command-comma>", self.show_settings)
            for name, callback in (
                ("OpenApplication", self.reopen),
                ("ReopenApplication", self.reopen),
                ("OpenDocument", self.open_documents),
                ("Quit", self.quit),
                ("ShowPreferences", self.show_settings),
                ("ShowHelp", self.show_help),
            ):
                root.tk.createcommand(f"::tk::mac::{name}", callback)
            # A root-owned menu remains valid when every Toplevel is closed.
            self.menu = tk.Menu(root, tearoff=False)
            self.add_utilities_menu(self.menu)
            self.add_file_menu(self.menu, self.close_active_window)
            root.configure(menu=self.menu)
        self.bind_close_all(root.bind_all)

    def bind_close_all(self, bind):
        if sys.platform == "darwin":
            bind("<Command-Option-w>", self.close_all_windows)
            bind("<Command-Option-KeyPress>", self.close_all_option_key)
        else:
            bind("<Control-Shift-W>", self.close_all_windows)

    def current_viewer(self) -> RFMViewer | None:
        windows = self.root._rfm_viewer_windows
        active = getattr(self.root, "_rfm_active_viewer", None)
        if active in windows and not active.workspace.closing and active.workspace.active is active:
            return active
        return next((doc for doc in reversed(windows)
                     if not doc.workspace.closing and doc.workspace.active is doc), None)

    def viewer(self) -> RFMViewer:
        return self.current_viewer() or RFMViewer(master=self.root)

    def reopen(self, *_args: object) -> None:
        if self.root._rfm_quitting:
            return
        windows = [
            window for window in self.root.winfo_children()
            if isinstance(window, tk.Toplevel) and window.winfo_exists()
        ]
        window = self.current_viewer() or (windows[-1] if windows else self.viewer())
        if isinstance(window, RFMViewer) and window._startup_chooser_frame is not None:
            window._startup_chooser_frame.refresh_recent_documents(list_recent_documents())
        if isinstance(window, RFMViewer):
            window.workspace.select(window, focus=False)
            window = window.workspace
        window.deiconify()
        window.lift()
        window.focus_set()

    def open_json(self, _event: object | None = None) -> None:
        self.viewer()._open_json()

    def open_documents(self, *paths: str) -> None:
        self.viewer()._on_macos_open_documents(*paths)

    def show_settings(self, _event: object | None = None) -> None:
        self.viewer()._show_settings()

    def show_help(self) -> None:
        self.viewer()._open_support_documentation()

    def add_utilities_menu(self, menu: tk.Menu) -> None:
        parent = menu
        if sys.platform == "darwin":
            parent = tk.Menu(menu, name="apple", tearoff=False)
            menu.add_cascade(label="RF Map Viewer", menu=parent)
            parent.add_command(label="About RF Map Viewer", command="::tk::mac::standardAboutPanel")
            parent.add_separator()
        utilities = tk.Menu(parent, tearoff=False)
        def populate():
            utilities.delete(0, "end")
            utilities.add_command(label="Add-ons…", command=self.manage_addons)
            commands = [item for item in self.addons.installed().values()
                        if item.compatible and "command" in item.contributes]
            if commands:
                utilities.add_separator()
            for item in sorted(commands, key=lambda entry: entry.name):
                key = item.shortcut_key
                shortcut = ""
                if key and self.addon_runtime.shortcuts.get(key) == item.id:
                    shortcut = ("⌘" if sys.platform == "darwin" else "Ctrl+") + key.upper()
                utilities.add_command(label=item.name + ("…" if not shortcut else ""), accelerator=shortcut,
                                      command=lambda key=item.id: self.open_addon(key))
            if sys.platform != "darwin":
                self.updates.add_menu_items(utilities, refresh_on_post=False)
        populate()
        utilities.configure(postcommand=populate)
        parent.add_cascade(label="Utilities", menu=utilities)
        if sys.platform == "darwin":
            self.updates.add_menu_items(parent)

    def manage_addons(self):
        if self.addons_window is None or not self.addons_window.winfo_exists():
            self.addons_window = AddonsWindow(self.root, self.addons, on_change=self.addons_changed,
                                              open_addon_ids=self._watched_utilities.values())
            self.watch_utility(self.addons_window)
        self.addons_window.lift()

    def active_addon_document(self):
        viewer = self.current_viewer()
        return viewer._addon_document() if viewer is not None and viewer._viewer_ready else None

    def workspace_documents(self):
        return tuple(viewer.workspace_document for viewer in self.root._rfm_viewer_windows
                     if viewer._viewer_ready)

    def active_workspace_document(self):
        viewer = self.current_viewer()
        return viewer.workspace_document if viewer is not None and viewer._viewer_ready else None

    def set_document_group(self, owner, partners):
        documents = self.workspace_documents()
        if owner not in documents or not owner._ready or any(doc not in documents or not doc._ready for doc in partners):
            return None
        members = {doc._viewer for doc in partners if doc is not owner}
        page = owner._viewer
        if not members:
            self.leave_document_group(owner)
            return None
        members.add(page)
        group = self.tab_membership.get(page)
        if group is None:
            names = {existing.name for existing in self.tab_membership.values()}
            while f"Group {self._next_group_number}" in names:
                self._next_group_number += 1
            color = tuple(GROUP_COLORS)[(self._next_group_number - 1) % len(GROUP_COLORS)]
            group = TabGroup(f"Group {self._next_group_number}", color)
            self._next_group_number += 1
        for member, old in list(self.tab_membership.items()):
            if old is group and member not in members:
                member.workspace.assign(member, None, notify=False)
        for candidate in self.root._rfm_viewer_windows:
            if candidate in members and self.tab_membership.get(candidate) is not group:
                candidate.workspace.assign(candidate, group, notify=False)
        self.groups_changed()
        return group.handle

    def leave_document_group(self, document):
        viewer = document._viewer
        if viewer in self.tab_membership:
            viewer.workspace.assign(viewer, None)

    def refresh_document_strips(self):
        for window in dict.fromkeys(viewer.workspace for viewer in self.root._rfm_viewer_windows):
            window.refresh()

    def groups_changed(self):
        self.refresh_document_strips()
        self.addon_runtime.event("groups_changed", None)
        self.refresh_workspace_controls()

    def schedule_navigation_actions(self):
        if self._refresh_actions_after is None:
            self._refresh_actions_after = self.root.after_idle(self._refresh_navigation_actions)

    def _refresh_navigation_actions(self):
        self._refresh_actions_after = None
        for viewer in self.root._rfm_viewer_windows:
            if viewer._viewer_ready and viewer.workspace.active is viewer and not viewer.workspace.closing:
                viewer._refresh_workspace_controls()

    def refresh_workspace_controls(self):
        ready = [viewer for viewer in self.root._rfm_viewer_windows if viewer._viewer_ready]
        group_sizes = Counter()
        if not self.addon_runtime.basic_sync_available:
            group_sizes.update(self.tab_membership[viewer] for viewer in ready if viewer in self.tab_membership)
        for viewer in ready:
            synced = self.addon_runtime.basic_sync.enabled or group_sizes[self.tab_membership.get(viewer)] > 1
            viewer._set_sync_overlay_stimulus(synced)
            viewer._refresh_workspace_controls()

    def refresh_file_labels(self):
        for viewer in self.root._rfm_viewer_windows:
            if viewer._viewer_ready:
                viewer._refresh_file_labels(force=True)

    def labels_saved(self, path: Path):
        # Atomic replacement changes the loaded inode, including lazy NPZ handles.
        # Reload through the normal path to retain unit selection and validate export provenance.
        for viewer in self.root._rfm_viewer_windows:
            if viewer._viewer_ready and viewer.data.path == path:
                if viewer._reload_active:
                    viewer._cancel_document_reload()
                # Existing Figure Studios own frozen snapshots and may contain unsaved layouts.
                # The next Figure Studio opened from this document must capture the replacement.
                viewer._figure_export_window = None
                viewer._reload_current_document()
            elif (not viewer._viewer_ready and viewer._startup_cancel_event is not None
                  and viewer.document_path is not None and viewer.document_path.resolve() == path):
                viewer._load_startup_document(path)

    def addons_changed(self):
        self.addon_runtime.refresh_providers()
        self.refresh_file_labels()
        self.refresh_workspace_controls()

    def open_addon(self, key, *, workspace_action=False):
        try:
            window = self.addon_runtime.open_command(key, workspace_action=workspace_action)
            if isinstance(window, tk.Toplevel):
                self.watch_utility(window, addon_id=key)
            return window
        except Exception as exc:
            messagebox.showerror("Open add-on", str(exc), parent=self.current_viewer() or self.root)

    def open_roi_annotation(self, window_type):
        viewer = self.current_viewer()
        if viewer is None or not viewer._viewer_ready:
            messagebox.showinfo("Annotate ROI", "Open a recording's RF map to annotate its probe units.", parent=self.root)
            return
        viewer._open_adn_annotation(window_type)
        return viewer._adn_window

    def add_file_menu(self, menu: tk.Menu, close: Callable[[], None]) -> None:
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(
            label="Open RF Map…",
            accelerator="⌘O" if sys.platform == "darwin" else "Ctrl+O",
            command=self.open_json,
        )
        self.add_recent_menu(file_menu)
        file_menu.add_separator()
        file_menu.add_command(
            label="Close Window",
            accelerator="⌘W" if sys.platform == "darwin" else "Ctrl+W",
            command=close,
        )
        self.add_close_all_command(file_menu)
        menu.add_cascade(label="File", menu=file_menu)

    def add_close_all_command(self, menu: tk.Menu) -> None:
        menu.add_command(
            label="Close All Windows",
            accelerator="Option-Command-w" if sys.platform == "darwin" else "Ctrl+Shift+W",
            command=self.close_all_windows,
        )

    def add_recent_menu(self, file_menu: tk.Menu) -> None:
        recent = tk.Menu(file_menu, tearoff=False)
        self._recent_menus.add(recent)
        recent.configure(postcommand=lambda: self.populate_recent_menu(recent, list_recent_documents()))
        self.populate_recent_menu(recent, list_recent_documents())
        file_menu.add_cascade(label="Open Recent", menu=recent)

    def populate_recent_menu(self, menu: tk.Menu, paths: Sequence[Path]) -> None:
        paths = tuple(paths)
        if paths == getattr(menu, "_rfm_recent_paths", None):
            return
        menu.delete(0, "end")
        for path in paths:
            menu.add_command(
                label=f"{path.name} — {path.parent}",
                command=lambda selected=path: self.viewer()._open_document_path(selected),
            )
        if not paths:
            menu.add_command(label="No Recent RF Maps", state="disabled")
        menu.add_separator()
        menu.add_command(
            label="Clear Recent", command=self.clear_recent_documents,
            state="normal" if paths else "disabled",
        )
        menu._rfm_recent_paths = paths

    def clear_recent_documents(self) -> None:
        clear_recent_documents()
        self.refresh_recent_documents()

    def refresh_recent_documents(self) -> None:
        paths = list_recent_documents()
        for menu in self._recent_menus:
            if menu.winfo_exists():
                self.populate_recent_menu(menu, paths)
        for window in self.root._rfm_viewer_windows:
            if window._startup_chooser_frame is not None:
                window._startup_chooser_frame.refresh_recent_documents(paths)

    def open_crosscorrelogram(self, window_type):
        window = self.root._rfm_crosscorrelogram_window
        if window is not None and window.winfo_exists():
            window.deiconify()
            window.lift()
            window.focus_set()
            return window
        viewer = self.current_viewer()
        session_dir, probe_name, unit_ids = None, "A", ()
        source = viewer.data.path if viewer is not None and viewer._viewer_ready else self.utility_source
        if source is not None:
            session_dir = next(
                (path for path in source.parents if _RECORDING_SESSION_RE.fullmatch(path.name)),
                None,
            )
            probe_name = (probe_name_for_json(source) or "ProbeA")[-1]
        if viewer is not None and viewer._viewer_ready:
            selected = viewer._selected_unit_id_value()
            if selected is not None:
                unit_ids = (selected,)
        window = window_type(
            self.root, session_dir=session_dir, probe_name=probe_name, unit_ids=unit_ids,
        )
        menu = tk.Menu(window, tearoff=False)
        self.add_utilities_menu(menu)
        self.add_file_menu(menu, window.destroy)
        window.configure(menu=menu)
        self.root._rfm_crosscorrelogram_window = window
        window.lift()
        window.focus_set()
        return window

    def watch_utility(self, window, addon_id=None):
        # Invoke the same close protocol as the title bar so unsaved edits and exports get a veto.
        if window in self._watched_utilities:
            return
        self._watched_utilities[window] = addon_id
        def close():
            protocol = window.protocol("WM_DELETE_WINDOW")
            if protocol:
                window.tk.call(protocol)
            else:
                window.destroy()
        bind_action(window, "w", close)
        self.bind_close_all(window.bind)
        def destroyed(event):
            if event.widget is not window:
                return
            self._watched_utilities.pop(window, None)
            if window is self.root._rfm_crosscorrelogram_window:
                self.root._rfm_crosscorrelogram_window = None
            if not self.root._rfm_quitting and self.root._rfm_utility_close_after is None:
                self.root._rfm_utility_close_after = self.root.after_idle(self.finish_utility_close)
        window.bind("<Destroy>", destroyed, add="+")

    def finish_utility_close(self) -> None:
        self.root._rfm_utility_close_after = None
        self.quit_if_no_windows()

    def quit_if_no_windows(self) -> None:
        if sys.platform == "darwin" or self.closing_all or self.root._rfm_quitting:
            return
        if any(isinstance(window, tk.Toplevel) and window is not self.updates.dialog
               for window in self.root.winfo_children()):
            return
        self.quit()

    def close_active_window(self) -> None:
        focused = self.root.focus_get()
        window = focused.winfo_toplevel() if focused is not None else self.current_viewer()
        if isinstance(window, RFInspector):
            window.withdraw()
        elif window is None:
            return
        elif any(window is getattr(viewer, "_adn_window", None) for viewer in self.root._rfm_viewer_windows):
            window.request_close()
        elif isinstance(window, DocumentWindow):
            window.active._close_window()
        elif isinstance(window, RFMViewer):
            window._close_window()
        elif window is not self.root:
            protocol = window.protocol("WM_DELETE_WINDOW")
            if protocol:
                window.tk.call(protocol)
            elif not hasattr(window, "can_close") or window.can_close():
                window.destroy()

    def close_all_windows(self, _event: object | None = None) -> str:
        if self._export_is_running("closing all windows"):
            return "break"
        if not self._confirm_windows():
            return "break"
        self.closing_all = True
        try:
            for window in tuple(self.root.winfo_children()):
                if isinstance(window, tk.Toplevel):
                    window.destroy()
        finally:
            self.closing_all = False
        self.quit_if_no_windows()
        return "break"

    def close_all_option_key(self, event: tk.Event) -> str | None:
        # Aqua may translate Option-W to ∑ without assigning a keysym.
        if event.char == "∑":
            return self.close_all_windows()
        return None

    def _export_is_running(self, action: str) -> bool:
        if not _active_export_jobs(self.root):
            return False
        messagebox.showinfo(
            "Export is running",
            f"Wait for all figure exports to finish before {action}.",
            parent=self.current_viewer() or self.root,
        )
        return True

    def _confirm_windows(self) -> bool:
        for window in self.root.winfo_children():
            if hasattr(window, "can_close") and not window.can_close():
                return False
        return all(window._confirm_adn_close() for window in self.root._rfm_viewer_windows)

    def quit(self, _event: object | None = None, *, relaunch_update: bool = False) -> None:
        if self.root._rfm_quitting or self._export_is_running("quitting RF Map Viewer"):
            return
        if not self._confirm_windows():
            return
        try:
            self.updates.install_on_exit(relaunch_update)
        except OSError as exc:
            self.updates.show_notice("Software Update", str(exc), error=True)
            if relaunch_update:
                return
        self.root._rfm_quitting = True
        if self.root._rfm_utility_close_after is not None:
            self.root.after_cancel(self.root._rfm_utility_close_after)
            self.root._rfm_utility_close_after = None
        _shutdown_export_executor(self.root)
        self.root.destroy()


class RFMViewer(tk.Frame):
    def __init__(
        self,
        data: RFMappingData | None = None,
        *,
        startup_path: Path | None = None,
        master: tk.Misc | None = None,
        workspace: DocumentWindow | None = None,
    ):
        if data is not None and startup_path is not None:
            raise ValueError("Provide at most one of data or startup_path")

        created_root = master is None
        if created_root:
            master = tk.Tk(useTk=False)
            if sys.platform == "darwin":
                # OpenApplication can arrive inside loadtk(). Stay in Tcl here:
                # entering a Python callback during Tk_Init aborts on macOS.
                master.tk.eval("""
                    namespace eval ::tk::mac {
                        variable rfmapOpenedApplication 0
                        proc OpenApplication {} {
                            set ::tk::mac::rfmapOpenedApplication 1
                        }
                    }
                """)
            master.loadtk()
            master.withdraw()
        self._app_root = master.winfo_toplevel()
        if not hasattr(self._app_root, "_rfm_viewer_windows"):
            self._app_root._rfm_settings_path = viewer_settings_path()
            self._app_root._rfm_settings = load_viewer_settings(
                self._app_root._rfm_settings_path
            )
            self._app_root._rfm_settings_window = None
            self._app_root._rfm_crosscorrelogram_window = None
            self._app_root._rfm_utility_close_after = None
            self._app_root._rfm_settings_tab = "General"
            self._app_root._rfm_viewer_windows = []
            self._app_root._rfm_quitting = False
            self._app_root._rfm_application = ViewerApplication(self._app_root)
        self.settings: ViewerSettings = self._app_root._rfm_settings
        self._sync_overlay_stimulus: str | None = None
        self.workspace = workspace if workspace is not None else DocumentWindow(self._app_root)
        super().__init__(self.workspace, borderwidth=0, highlightthickness=0)
        self.document_path = data.path if data is not None else startup_path
        self.document_title = "RF Map Viewer"
        self.file_labels: tuple[str, ...] = ()
        # Existing launchers and smoke tools can still address a viewer's native window.
        self.geometry = self.workspace.geometry
        self.title = self.workspace.title
        self.maxsize = self.workspace.maxsize
        self.resizable = self.workspace.resizable
        self.protocol = self.workspace.protocol
        self.withdraw = self.workspace.withdraw
        self.lift = self.workspace.lift
        self._app_root._rfm_viewer_windows.append(self)
        self._quitting = False
        self._viewer_ready = False
        self._rf_detection_overlay = None
        self._pair_apply_in_progress = False
        self.workspace_document = WorkspaceDocument(self)
        self._addon_navigation_state = None
        self._unit_cache_after: str | None = None
        self._unit_cache_count = 0
        self._unit_cache_waiting = False
        self._reload_generation = 0
        self._reload_active = False
        self._reload_after = None
        self._reload_cancel_event = None
        self._reload_result_queue = queue.SimpleQueue()
        self._reload_candidate = None
        self._reload_companions = None
        self._reload_request = None
        self._reload_previous = None
        self._reload_loading_stage = None
        self._optional_loading_stage = None
        self._loading_progress_mode = None
        self._startup_after: str | None = None
        self._startup_poll_after: str | None = None
        self._startup_generation = 0
        self._startup_cancel_event: threading.Event | None = None
        self._startup_result_queue: queue.SimpleQueue[
            tuple[int, Path, RFMappingData | None, Exception | None]
        ] = queue.SimpleQueue()
        self._startup_loading_frame: ttk.Frame | None = None
        self._startup_progress: ttk.Progressbar | None = None
        self._startup_chooser_frame: WelcomeFrame | None = None
        self._optional_autoload_after: str | None = None
        self._optional_poll_after: str | None = None
        self._optional_autoload_generation = 0
        self._optional_result_queue: queue.SimpleQueue[dict[str, object]] = (
            queue.SimpleQueue()
        )
        self._waveform_poll_after: str | None = None
        self._waveform_generation = 0
        self._waveform_result_queue: queue.SimpleQueue[WaveformLoadResult] = (
            queue.SimpleQueue()
        )
        self._waveform_worker_running = False
        self._waveform_pending_request: tuple[
            int, RFMappingData, tuple[int, str]
        ] | None = None
        self._redraw_after: str | None = None
        self._focus_after: str | None = None
        self._optional_redraw_after: str | None = None
        self._optional_redraw_dirty: set[str] = set()
        self._pending_open_documents: list[Path] = []
        self._show_settings_when_ready = False
        self._figure_export_window: FigureExportWindow | None = None
        self._base_bin_cache: tuple[Sequence[float], float] | None = None
        self._time_groups_cache: tuple[
            Sequence[float], str, tuple[AxisGroup, ...]
        ] | None = None
        self.workspace.add(self)
        self._install_application_handlers()
        opened_application = False
        if created_root and sys.platform == "darwin":
            opened_application = self.tk.getboolean(
                self.tk.getvar("::tk::mac::rfmapOpenedApplication")
            )
            self.tk.call("unset", "::tk::mac::rfmapOpenedApplication")

        if data is not None:
            self._initialize_viewer(data)
        elif startup_path is not None:
            self._build_startup_menu()
            self._show_startup_loading_shell(startup_path)
            self._startup_after = self.after(
                STARTUP_EVENT_WAIT_MS,
                lambda path=startup_path: self._load_startup_document(path),
            )
        else:
            self._build_startup_menu()
            self._show_startup_chooser_shell()
            if opened_application:
                self._dispatch_macos_open_application()

    def _initialize_viewer(self, data: RFMappingData) -> None:
        self._remove_startup_chooser_shell()
        self._remove_startup_loading_shell()
        self.data = data
        self.settings = self._app_root._rfm_settings
        self.document_path = data.path
        self.document_title = f"{data.path.name} — RF Map Viewer"
        if not any(doc._viewer_ready for doc in self.workspace.pages):
            self.geometry("1440x900")
            self.workspace.minsize(1120, 720)

        self.unit_idx = tk.IntVar(self, value=0)
        self._selected_unit_id = data.unit_pool[0]
        self._last_supported_unit_id = data.unit_pool[0]
        value_mode = self.settings.rf_value_mode
        if not data.supports_value_mode(value_mode):
            value_mode = VALUE_MODE_COUNT
        self.value_mode_var = tk.StringVar(self, value=value_mode)
        self.bin_var = tk.IntVar(self, value=0)
        self.range_start_var = tk.IntVar(self, value=0)
        self.range_end_var = tk.IntVar(self, value=data.n_bins - 1)
        plot_start_ms, plot_end_ms = self._default_plot_time_bounds_ms()
        self.range_start_ms_var = tk.StringVar(self, value=format_ms(plot_start_ms))
        self.range_end_ms_var = tk.StringVar(self, value=format_ms(plot_end_ms))
        self.rf_subtract_var = tk.BooleanVar(self, value=False)
        self.subtract_start_ms_var = tk.StringVar(self, value="0")
        self.subtract_end_ms_var = tk.StringVar(self, value="80")
        self._reset_rf_window_defaults()
        self.flip_y_var = tk.BooleanVar(self, value=self.settings.rf_flip_y)
        self.palette_var = tk.StringVar(self, value=self.settings.rf_palette)
        self.polar_radius_var = tk.StringVar(self, value=self.settings.rf_polar_radius)
        self.polar_layout_var = tk.BooleanVar(self, value=self.settings.rf_polar_layout)
        self.rf_result_overlay_enabled_var = tk.BooleanVar(self, value=self.settings.rf_result_overlay_enabled)
        self.rf_result_overlay_vars = {
            layer: tk.BooleanVar(self, value=layer in self.settings.rf_result_overlay_layers)
            for layer in RF_RESULT_OVERLAY_LAYERS
        }
        self.rgb_mode_var = tk.BooleanVar(self, value=self.settings.rf_rgb_mode)
        self.x_bins_var = tk.IntVar(
            self, value=min(data.n_x, self.settings.rf_x_bins or data.n_x)
        )
        self.y_bins_var = tk.IntVar(
            self, value=min(data.n_y, self.settings.rf_y_bins or data.n_y)
        )
        self.time_res_ms_var = tk.StringVar(
            self, value=format_ms(max(self._base_bin_ms(), self.settings.rf_time_resolution_ms))
        )
        self._last_time_group_count = data.n_bins
        self._last_time_groups = [(index, index) for index in range(data.n_bins)]
        self.smooth_radius_var = tk.IntVar(self, value=self.settings.rf_smooth_radius)
        self.show_tuning_curve_var = tk.BooleanVar(self, value=self.settings.show_tuning_curve)
        self.show_waveform_var = tk.BooleanVar(self, value=self.settings.show_waveform)
        self.show_probe_layout_var = tk.BooleanVar(self, value=self.settings.show_probe_layout)
        self.tuning_plot_mode_var = tk.StringVar(self, value=self.settings.tuning_plot_mode)
        self.tuning_layout_var = tk.StringVar(self, value=self.settings.tuning_layout)
        self.tuning_display_bins_var = tk.IntVar(self, value=self.settings.tuning_display_bins)
        self.tuning_smoothing_var = tk.BooleanVar(self, value=self.settings.tuning_smoothing)
        self.tuning_smooth_sigma_var = tk.DoubleVar(self, value=self.settings.tuning_smooth_sigma)
        self.tuning_compare_scale_var = tk.BooleanVar(
            self, value=self.settings.tuning_compare_scale
        )
        self.waveform_channel_mode_var = tk.StringVar(
            self, value=self.settings.waveform_channel_mode
        )
        self.selected_cell: CellRef | None = None
        self.hover_cell: CellRef | None = None
        self.json_paths: list[Path] = []
        self._json_choice_to_path: dict[str, Path] = {}
        self._canvas_layouts: dict[str, dict[str, object]] = {}
        self._timeline_cells: list[dict[str, object]] = []
        self._timeline_cells_by_bin: dict[int, dict[str, object]] = {}
        self._timeline_preview_cache_key: tuple[object, ...] | None = None
        self._timeline_preview_images: dict[int, object] = {}
        self._timeline_preview_high = 1.0
        self._timeline_range_anchor: int | None = None
        self._timeline_scroll_fraction = 0.0
        self._restoring_timeline_scroll = False
        self._tab_keys: dict[str, str] = {}
        self._hover_signature: tuple[object, ...] | None = None
        self._hover_tooltip_text = ""
        self.probe_geometry: ProbeGeometry | None = None
        self.tuning_curve_data: TuningCurveData | None = None
        self._tuning_curve_error: str | None = None
        self._tuning_curve_candidate: Path | None = None
        self._tuning_processed_cache: tuple[object, ...] | None = None
        self._tuning_scale_cache: tuple[object, ...] | None = None
        self._probe_static_signature: tuple[object, ...] | None = None
        self.waveform_payload: Mapping[str, object] | None = None
        self._waveform_payload_key: tuple[int, str] | None = None
        self._waveform_loading_key: tuple[int, str] | None = None
        self._waveform_error: str | None = None
        self._waveform_error_key: tuple[int, str] | None = None
        self.spatial_region: SpatialRegion | None = None
        self.only_adn_var = tk.BooleanVar(self, value=False)
        self.adn_unit_ids: set[int] = set()
        self.roi_name = remembered_roi(data.path, self._app_root._rfm_settings_path.with_name("roi-name.json"))
        self._adn_path = adn_selection_path(data.path, self.roi_name)
        self._adn_window = None
        self._probe_drag_start: tuple[float, float] | None = None
        self._probe_drag_end: tuple[float, float] | None = None
        self._probe_press_canvas: tuple[float, float] | None = None
        self._probe_drag_moved = False
        self._probe_canvas_transform: tuple[float, float, float, float] | None = None
        self._probe_hit_points: list[tuple[float, float, ProbeUnitPosition]] = []
        self.probe_collapsed_var = tk.BooleanVar(self, value=True)
        self.tuning_collapsed_var = tk.BooleanVar(self, value=True)
        self._sidebar_auto_visibility = True
        self._tuning_auto_visibility = True
        self._sidebar_companion_state: tuple[bool, bool, bool] | None = None
        self.display_expanded_var = tk.BooleanVar(self, value=False)

        self._mac_workspace = configure_document_style(self)
        self.workspace_styles = configure_workspace_styles(self)
        self._pane_icons = document_icons(self)
        self._build_layout()
        self._build_menu()
        self._wire_events()
        self._sync_optional_view_visibility(redraw=False)
        self._sync_json_menu()
        self._sync_unit_combo()
        self._sync_tab_visibility()
        self._select_tab_key(self.settings.default_viewer_tab)
        self._update_all()
        self._viewer_ready = True
        self._refresh_file_labels()
        record_recent_document(data.path)
        self._app_root._rfm_application.refresh_recent_documents()
        self._start_unit_cache()
        self._workspace_documents_changed("ready")
        self.workspace.refresh()
        self.workspace.deiconify()
        allow_macos_fullscreen_resize(self.workspace)
        if self.workspace.active is self:
            self.lift()
            if self.tk.call("tk", "windowingsystem") == "win32":
                # Closing the previous window can still have FocusIn queued.
                # Request focus with the raise; Tk defers it if the canvas is unmapped.
                self._focus_active_canvas()
            else:
                self._focus_after = self.after_idle(self._focus_active_canvas)
        self._schedule_optional_autoload()
        pending_documents = tuple(self._pending_open_documents)
        self._pending_open_documents.clear()
        for pending_path in pending_documents:
            self._open_external_companion(pending_path)
        if self._show_settings_when_ready:
            self._show_settings_when_ready = False
            self.after_idle(self._show_settings)

    def _unit_loading_message(self) -> str | None:
        index = self._local_unit_index(self._selected_unit_id_value())
        archive = self.data.unit_archive
        if archive is None or index is None or self.data.unit_is_available(index):
            return None
        error = archive.error
        if error is not None:
            return f"Unit cache paused: {error[1]} — use Retry below."
        return f"Loading cluster {self._selected_unit_id_value()}…"

    def _stop_unit_cache(self) -> None:
        if self._unit_cache_after is not None:
            self.after_cancel(self._unit_cache_after)
            self._unit_cache_after = None

    def _start_unit_cache(self) -> None:
        self._stop_unit_cache()
        self._unit_cache_count = 0
        self.unit_cache_retry.grid_remove()
        self.export_toolbar_button.state(["!disabled"])
        archive = self.data.unit_archive
        if archive is None:
            self.unit_cache_frame.grid_remove()
            return
        self.unit_cache_frame.grid()
        if archive.cache_count < self.data.n_units:
            self.export_toolbar_button.state(["disabled"])
        self.unit_cache_progress.configure(maximum=self.data.n_units,
                                           value=archive.cache_count)
        self.unit_cache_label.configure(text=f"Caching {archive.cache_count} / {self.data.n_units}")
        # Let Tk present the first plot before starting background reads.
        self._unit_cache_after = self.after_idle(self._begin_unit_cache)

    def _begin_unit_cache(self) -> None:
        self._unit_cache_after = None
        if self._quitting:
            return
        self.data.unit_archive.start_preload()
        self._poll_unit_cache()

    def _retry_unit_cache(self) -> None:
        self.data.unit_archive.start_preload(retry=True)
        self.unit_cache_retry.grid_remove()
        self._stop_unit_cache()
        self._poll_unit_cache()

    def _poll_unit_cache(self) -> None:
        self._unit_cache_after = None
        if self._quitting:
            return
        archive = self.data.unit_archive
        count = archive.cache_count
        error = archive.error
        self.unit_cache_progress.configure(value=count)
        self.unit_cache_label.configure(text=(
            f"Cache paused ({count} / {self.data.n_units})" if error is not None
            else f"Cached {count} / {self.data.n_units}"
        ))
        if error is not None:
            self.unit_cache_retry.grid()
        if count != self._unit_cache_count:
            self._unit_cache_count = count
            selected = self._selected_unit_id_value()
            if self.settings.rf_filter_units_with_zero_bins:
                # Previously uncached units can leave the available navigation list.
                self._app_root._rfm_application.addon_runtime.event("units_changed", self.workspace_document)
            self._reconcile_unit_filter_selection()
            if selected != self._selected_unit_id_value() or self._unit_cache_waiting:
                self._unit_cache_waiting = False
                self._update_all()
            else:
                self._draw_probe_canvas()
        if error is not None:
            self.status_label.configure(text=error[1])
            return
        if count == self.data.n_units:
            self.export_toolbar_button.state(["!disabled"])
            self._unit_cache_after = self.after(1000, self._hide_unit_cache)
        else:
            self._unit_cache_after = self.after(100, self._poll_unit_cache)

    def _hide_unit_cache(self) -> None:
        self._unit_cache_after = None
        self.unit_cache_frame.grid_remove()

    def _sync_loading_progress(self) -> None:
        """Show companion work separately from the RF unit cache fraction."""
        if not self._viewer_ready or self._quitting:
            return
        names = {
            "rf": "RF data", "companions": "companions", "probe": "probe geometry",
            "tuning": "tuning curve", "waveform": "waveform", "results": "saved results",
        }
        archive = None
        if self._reload_active:
            candidate = self._reload_candidate
            archive = candidate.unit_archive if candidate is not None else None
            parts = []
            if archive is not None:
                parts.append(f"RF units {archive.cache_count} / {candidate.n_units}")
            if self._reload_companions is None:
                parts.append(names[self._reload_loading_stage or "rf"])
            text = "Reloading " + " · ".join(parts)
            busy = self._reload_companions is None
        else:
            parts = []
            if self._optional_loading_stage is not None:
                parts.append(names[self._optional_loading_stage])
            if self.show_waveform_var.get() and self._waveform_loading_key is not None:
                parts.append(f"waveform (unit {self._waveform_loading_key[0]})")
            if not parts:
                self.reload_progress.stop()
                self._loading_progress_mode = None
                self.reload_frame.grid_remove()
                return
            text = "Loading " + " · ".join(parts)
            busy = True
        mode = "indeterminate" if busy else "determinate"
        if mode != self._loading_progress_mode:
            self.reload_progress.stop()
            self.reload_progress.configure(mode=mode)
            if busy:
                self.reload_progress.configure(maximum=100, value=0)
                self.reload_progress.start(15)
            self._loading_progress_mode = mode
        if not busy and archive is not None:
            self.reload_progress.configure(maximum=candidate.n_units, value=archive.cache_count)
        self.reload_label.configure(text=text + ("…" if busy else ""))
        self.reload_frame.grid()

    def _focus_active_canvas(self) -> None:
        if self._focus_after is not None:
            self.after_cancel(self._focus_after)
            self._focus_after = None
        try:
            if self.winfo_exists() and self._app_root._rfm_active_viewer is self:
                # The withdrawn Tk root or native file chooser can still own
                # keyboard focus when the document's first plot appears.
                if self._active_tab_key() == "results":
                    self.canvases["rf"].focus_force()
                else:
                    self.canvases[self._active_tab_key()].focus_force()
        except tk.TclError:
            pass

    def _load_startup_document(self, path: Path) -> None:
        self._startup_after = None
        if self._quitting or self._viewer_ready:
            return
        self._startup_generation += 1
        generation = self._startup_generation
        if self._startup_cancel_event is not None:
            self._startup_cancel_event.set()
        cancel_event = threading.Event()
        self._startup_cancel_event = cancel_event
        path = Path(path).expanduser()
        self._remove_startup_chooser_shell()
        self._show_startup_loading_shell(path)

        def decode_document() -> None:
            try:
                if path.stat().st_size >= ASYNC_DOCUMENT_LOAD_BYTES:
                    data = RFMappingData(
                        path, isolated=True, cancelled=cancel_event.is_set
                    )
                else:
                    data = RFMappingData(path)
            except Exception as exc:
                if not cancel_event.is_set():
                    self._startup_result_queue.put((generation, path, None, exc))
            else:
                if not cancel_event.is_set():
                    self._startup_result_queue.put((generation, path, data, None))
                else:
                    data.close()

        threading.Thread(
            target=decode_document,
            name=f"rf-map-load-{generation}",
            daemon=True,
        ).start()
        self._schedule_startup_result_poll()

    def _show_startup_loading_shell(self, path: Path) -> None:
        if self._startup_loading_frame is None:
            if len(self.workspace.pages) == 1:
                self.geometry("560x160")
                self.workspace.minsize(480, 150)
            frame = ttk.Frame(self, padding=24)
            frame.pack(fill="both", expand=True)
            frame.columnconfigure(0, weight=1)
            ttk.Label(
                frame,
                text="Opening…",
                font=("TkDefaultFont", 15, "bold"),
            ).grid(row=0, column=0, sticky="w")
            self._startup_path_label = ttk.Label(
                frame,
                text="",
                foreground="#667085",
                wraplength=500,
            )
            self._startup_path_label.grid(row=1, column=0, sticky="ew", pady=(8, 16))
            progress = ttk.Progressbar(frame, mode="indeterminate")
            progress.grid(row=2, column=0, sticky="ew")
            progress.start(12)
            self._startup_loading_frame = frame
            self._startup_progress = progress
        self._startup_path_label.configure(text=path.name)
        self.document_path = path
        self.document_title = f"Opening {path.name} — RF Map Viewer"
        self.workspace.refresh()
        self.workspace.deiconify()

    def _show_startup_chooser_shell(self) -> None:
        """Keep document opening optional so Utilities remain available."""

        from rfmapping_viewer.welcome import WELCOME_SIZE, WelcomeFrame

        if self._startup_chooser_frame is not None:
            return
        width, height = WELCOME_SIZE
        self.geometry(f"{width}x{height}")
        self.workspace.minsize(width, height)
        self.workspace.resizable(False, False)
        frame = WelcomeFrame(
            self,
            open_document=self._open_json,
            open_recent=self._open_document_path,
        )
        frame.pack(fill="both", expand=True)
        frame.refresh_recent_documents(list_recent_documents())
        self._startup_chooser_frame = frame
        self.document_path = None
        self.document_title = "RF Map Viewer"
        self.workspace.refresh()
        set_macos_welcome_chrome(self.workspace, True)
        self.workspace.deiconify()
        self.lift()

    def _clear_recent_documents(self) -> None:
        self._app_root._rfm_application.clear_recent_documents()

    def _remove_startup_chooser_shell(self) -> None:
        if self._startup_chooser_frame is not None:
            self._startup_chooser_frame.destroy()
            self._startup_chooser_frame = None
            set_macos_welcome_chrome(self.workspace, False)
            self.workspace.resizable(True, True)

    def _remove_startup_loading_shell(self) -> None:
        if self._startup_progress is not None:
            self._startup_progress.stop()
            self._startup_progress = None
        if self._startup_loading_frame is not None:
            self._startup_loading_frame.destroy()
            self._startup_loading_frame = None

    def _schedule_startup_result_poll(self) -> None:
        if self._startup_poll_after is None:
            self._startup_poll_after = self.after(30, self._poll_startup_result)

    def _poll_startup_result(self) -> None:
        self._startup_poll_after = None
        matching: tuple[int, Path, RFMappingData | None, Exception | None] | None = None
        while True:
            try:
                candidate = self._startup_result_queue.get_nowait()
            except queue.Empty:
                break
            if candidate[0] == self._startup_generation:
                matching = candidate
            elif candidate[2] is not None:
                candidate[2].close()
        if matching is None:
            if not self._quitting and not self._viewer_ready:
                self._schedule_startup_result_poll()
            return
        _generation, _path, data, error = matching
        if error is not None:
            messagebox.showerror("Could not open RF map", str(error), parent=self)
            self._remove_startup_loading_shell()
            if len(self.workspace.pages) > 1:
                self.destroy()
            else:
                self._show_startup_chooser_shell()
            return
        assert data is not None
        self._initialize_viewer(data)

    def _cancel_startup_callback(self) -> None:
        self._startup_generation += 1
        cancel_event = self._startup_cancel_event
        if cancel_event is not None:
            cancel_event.set()
            self._startup_cancel_event = None
        if self._startup_after is None:
            pass
        else:
            try:
                self.after_cancel(self._startup_after)
            except tk.TclError:
                pass
            self._startup_after = None
        if self._startup_poll_after is not None:
            try:
                self.after_cancel(self._startup_poll_after)
            except tk.TclError:
                pass
            self._startup_poll_after = None

    def destroy(self) -> None:
        if self._quitting:
            return
        if (
            not self._app_root._rfm_quitting
            and _active_export_jobs(self._app_root, self)
        ):
            messagebox.showinfo(
                "Export is running",
                "Wait for this window's export to finish before closing it.",
                parent=self,
            )
            return
        self._quitting = True
        self._cancel_document_reload()
        self._stop_unit_cache()
        if self._viewer_ready:
            self.data.close()
        self._cancel_startup_callback()
        if self._optional_autoload_after is not None:
            try:
                self.after_cancel(self._optional_autoload_after)
            except tk.TclError:
                pass
            self._optional_autoload_after = None
        self._optional_autoload_generation += 1
        if self._optional_poll_after is not None:
            try:
                self.after_cancel(self._optional_poll_after)
            except tk.TclError:
                pass
            self._optional_poll_after = None
        self._waveform_generation += 1
        self._waveform_pending_request = None
        if self._waveform_poll_after is not None:
            try:
                self.after_cancel(self._waveform_poll_after)
            except tk.TclError:
                pass
            self._waveform_poll_after = None
        if self._redraw_after is not None:
            try:
                self.after_cancel(self._redraw_after)
            except tk.TclError:
                pass
            self._redraw_after = None
        if self._optional_redraw_after is not None:
            try:
                self.after_cancel(self._optional_redraw_after)
            except tk.TclError:
                pass
            self._optional_redraw_after = None
        if self._focus_after is not None:
            try:
                self.after_cancel(self._focus_after)
            except tk.TclError:
                pass
            self._focus_after = None
        windows = self._app_root._rfm_viewer_windows
        if self in windows:
            windows.remove(self)
        if getattr(self._app_root, "_rfm_active_viewer", None) is self:
            self._app_root._rfm_active_viewer = None
        if self._viewer_ready and not self._app_root._rfm_quitting:
            self._workspace_documents_changed("closed")
        closing_workspace = self.workspace.closing
        try:
            super().destroy()
            self.workspace.remove(self)
        except tk.TclError:
            return
        if self._app_root._rfm_quitting:
            return
        app = self._app_root._rfm_application
        successor = app.current_viewer()
        self._app_root._rfm_active_viewer = successor
        settings_window = self._app_root._rfm_settings_window
        if settings_window is not None and settings_window.owner is self:
            if successor is None:
                settings_window._close()
            else:
                settings_window.owner = successor
                settings_window.transient(successor.workspace)
        if not windows and not closing_workspace:
            self._quit_if_no_windows()

    def _quit_if_no_windows(self) -> None:
        self._app_root._rfm_application.quit_if_no_windows()

    def _build_menu(self) -> None:
        menu = tk.Menu(self, tearoff=False)
        self._add_utilities_menu(menu)

        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(
            label="Open RF Map…",
            accelerator="⌘O" if sys.platform == "darwin" else "Ctrl+O",
            command=self._open_json,
        )
        self._add_recent_menu(file_menu)
        file_menu.add_command(
            label="Reload Current Document",
            accelerator="⌘R" if sys.platform == "darwin" else "Ctrl+R",
            command=self._reload_current_document,
        )
        self._discovered_json_menu = tk.Menu(file_menu, tearoff=False)
        file_menu.add_cascade(
            label="Open Discovered RF Map",
            menu=self._discovered_json_menu,
        )
        file_menu.add_command(
            label="Attach Probe Geometry…",
            command=self._attach_probe_geometry,
        )
        file_menu.add_command(
            label="Export Figures…",
            accelerator="⌘E" if sys.platform == "darwin" else "Ctrl+E",
            command=self._open_figure_exporter,
        )
        file_menu.add_command(
            label="Attach Tuning Curves…",
            command=self._attach_tuning_curve,
        )
        file_menu.add_separator()
        file_menu.add_command(
            label="Export Displayed Data CSV…",
            accelerator="⇧⌘E" if sys.platform == "darwin" else "Ctrl+Shift+E",
            command=self._export_current_matrix,
        )
        file_menu.add_separator()
        file_menu.add_command(
            label="Close Document",
            accelerator="⌘W" if sys.platform == "darwin" else "Ctrl+W",
            command=self._app_root._rfm_application.close_active_window,
        )
        self._app_root._rfm_application.add_close_all_command(file_menu)
        menu.add_cascade(label="File", menu=file_menu)
        self._file_menu = file_menu

        navigate_menu = tk.Menu(menu, tearoff=False)
        navigate_menu.add_command(label="Previous Unit", accelerator="←  or  [", command=lambda: self._step_unit(-1))
        navigate_menu.add_command(label="Next Unit", accelerator="→  or  ]", command=lambda: self._step_unit(1))
        navigate_menu.add_separator()
        navigate_menu.add_command(label="Previous Timeline Bin", accelerator="↑", command=lambda: self._step_timeline_bin(-1))
        navigate_menu.add_command(label="Next Timeline Bin", accelerator="↓", command=lambda: self._step_timeline_bin(1))
        navigate_menu.add_command(
            label="Decrease Time Resolution",
            accelerator="⇧,",
            command=lambda: self._step_time_resolution(1.0),
        )
        navigate_menu.add_command(
            label="Increase Time Resolution",
            accelerator="⇧.",
            command=lambda: self._step_time_resolution(-1.0),
        )
        navigate_menu.add_separator()
        navigate_menu.add_command(
            label="Show Full Timeline Range",
            accelerator="Esc",
            command=self._clear_timeline_selection,
        )
        menu.add_cascade(label="Navigate", menu=navigate_menu)
        self._navigate_menu = navigate_menu

        view_menu = tk.Menu(menu, tearoff=False)
        for tab_index, (key, title) in enumerate(VIEWER_TABS.items()):
            view_menu.add_command(
                label=title,
                accelerator=str(tab_index + 1),
                command=lambda key=key: self._select_tab_key(key),
            )
        view_menu.add_separator()
        view_menu.add_command(label="Inspector…", command=self._show_inspector)
        view_menu.add_separator()
        view_menu.add_command(label="Invert Y", accelerator="F", command=self._toggle_flip_y)
        view_menu.add_command(
            label="Toggle Polar Layout",
            accelerator="P",
            command=self._toggle_polar_layout,
        )
        view_menu.add_command(
            label="Cycle Palette",
            accelerator="⇧P",
            command=self._cycle_palette,
        )
        view_menu.add_separator()
        view_menu.add_checkbutton(
            label="Subtract RF Windows (A − B)",
            accelerator="−",
            variable=self.rf_subtract_var,
            command=self._on_rf_mode_changed,
        )
        view_menu.add_command(
            label="Show Display Options",
            accelerator="D",
            command=self._toggle_display_controls,
        )
        self._display_options_menu_index = view_menu.index("end")
        view_menu.add_command(
            label="Show Filtered Units",
            accelerator="⌘⇧." if sys.platform == "darwin" else "Ctrl+Shift+.",
            command=self._toggle_zero_bin_filter,
        )
        self._unit_filter_menu_index = view_menu.index("end")
        view_menu.add_checkbutton(
            label=f"Only ROI · {self.roi_name}", variable=self.only_adn_var,
            command=self._on_only_adn_toggled,
        )
        self._roi_menu_index = view_menu.index("end")
        self._view_menu = view_menu
        if sys.platform != "darwin":
            view_menu.add_separator()
            self._add_settings_command(view_menu)
        menu.add_cascade(label="View", menu=view_menu)

        self._add_help_menu(menu, document_open=True)
        self._menu = menu
        if self.workspace.active is self:
            self.workspace.configure(menu=menu)

    def _add_utilities_menu(self, menu: tk.Menu) -> None:
        self._app_root._rfm_application.add_utilities_menu(menu)

    def _add_settings_command(self, menu: tk.Menu) -> None:
        menu.add_command(label="Settings…", accelerator="Ctrl+,", command=self._show_settings)

    def _add_help_menu(self, menu: tk.Menu, *, document_open: bool) -> None:
        help_menu = tk.Menu(menu, name="help", tearoff=False)
        if document_open:
            help_menu.add_command(label="Keyboard Shortcuts", accelerator="?", command=self._show_shortcuts)
            help_menu.add_separator()
        help_menu.add_command(label="Support Documentation", command=self._open_support_documentation)
        help_menu.add_separator()
        help_menu.add_command(label="About RF Map Viewer", command=self._show_about)
        menu.add_cascade(label="Help", menu=help_menu)
        self._help_menu = help_menu

    def _build_startup_menu(self) -> None:
        menu = tk.Menu(self, tearoff=False)
        self._add_utilities_menu(menu)
        self._add_startup_file_menu(menu, self._close_window)
        if sys.platform != "darwin":
            view_menu = tk.Menu(menu, tearoff=False)
            self._add_settings_command(view_menu)
            menu.add_cascade(label="View", menu=view_menu)
        self._add_help_menu(menu, document_open=False)
        self._menu = menu
        if self.workspace.active is self:
            self.workspace.configure(menu=menu)

    def _add_startup_file_menu(self, menu: tk.Menu, close: Callable[[], None]) -> None:
        self._app_root._rfm_application.add_file_menu(menu, close)

    def _add_recent_menu(self, file_menu: tk.Menu) -> None:
        self._app_root._rfm_application.add_recent_menu(file_menu)

    def _open_crosscorrelogram(self) -> None:
        self._app_root._rfm_application.open_addon("ccg")

    def _build_layout(self) -> None:
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        body_row = 2 if self._mac_workspace else 0
        self.rowconfigure(body_row, weight=1)
        if self._mac_workspace:
            toolbar = ttk.Frame(self, style=self.workspace_styles.toolbar, padding=(12, 6))
            toolbar.grid(row=0, column=0, columnspan=2, sticky="ew")
            self._build_document_commands(toolbar)
            tk.Frame(self, height=1, background=self.workspace_styles.line).grid(
                row=1, column=0, columnspan=2, sticky="ew"
            )

        sidebar = ttk.Frame(self, style="Sidebar.TFrame",
                            padding=(12, 10) if self._mac_workspace else (12, 16))
        sidebar.grid(row=body_row, column=0, sticky="nsew")
        sidebar.columnconfigure(0, weight=1)
        self.sidebar_panel = sidebar
        self.sidebar_frame = sidebar
        if self._mac_workspace:
            tk.Frame(sidebar, width=1, background="#c7ccd3").place(
                relx=1, rely=0, relheight=1, anchor="ne", bordermode="outside"
            )
        else:
            self.sidebar_collapsed_rail = ttk.Frame(self, style="Sidebar.TFrame", padding=(4, 10))
            ttk.Button(
                self.sidebar_collapsed_rail, image=self._pane_icons["leading"],
                text="Show probe", width=0, command=self._toggle_probe_collapsed,
            ).grid(row=0, column=0, sticky="n")
            self.sidebar_collapsed_rail.grid(row=0, column=0, sticky="ns")
            self.sidebar_collapsed_rail.grid_remove()

        main = ttk.Frame(self, style="Panel.TFrame")
        main.grid(row=body_row, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(2, weight=1)

        self._build_sidebar(sidebar)
        self._build_main(main)
        self._build_waveform_zoom_overlay()

    def _build_sidebar(self, parent: ttk.Frame) -> None:
        row = 0
        if not self._mac_workspace:
            sidebar_header = ttk.Frame(parent, style="Sidebar.TFrame")
            sidebar_header.grid(row=row, column=0, sticky="ew", pady=(0, 5))
            sidebar_header.columnconfigure(1, weight=1)
            self.probe_fold_button = ttk.Button(
                sidebar_header,
                image=self._pane_icons["leading"],
                text="Hide sidebar",
                width=0,
                command=self._toggle_probe_collapsed,
            )
            self.probe_fold_button.grid(row=0, column=0, sticky="w", padx=(0, 5))
            row += 1
        self.addon_status_label = ttk.Label(
            parent,
            text="",
            style="SidebarMuted.TLabel",
            wraplength=220,
            justify="left",
        )
        self.addon_status_label.grid(row=row, column=0, sticky="ew", pady=(2, 8))
        self.addon_status_label.grid_remove()
        row += 1

        self.probe_section = ttk.Frame(parent, style="Sidebar.TFrame")
        self.probe_section.grid(row=row, column=0, sticky="nsew", pady=(10, 0))
        self.probe_section.columnconfigure(0, weight=1)
        self.probe_section.rowconfigure(1, weight=1)
        self._probe_section_row = row
        parent.rowconfigure(row, weight=1)

        probe_header = ttk.Frame(self.probe_section, style="Sidebar.TFrame")
        probe_header.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        probe_header.columnconfigure(0, weight=1)
        ttk.Label(probe_header, text="Probe layout" if self._mac_workspace else "Probe",
                  style="SidebarTitle.TLabel" if self._mac_workspace else "Section.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.clear_spatial_button = ttk.Button(
            probe_header,
            text="Clear",
            width=6,
            command=self._clear_spatial_filter,
        )
        self.clear_spatial_button.grid(row=0, column=1, sticky="e")
        row += 1

        self.probe_canvas = tk.Canvas(
            self.probe_section,
            width=240,
            height=330,
            background="#ffffff",
            highlightthickness=1,
            highlightbackground="#d7d9de",
        )
        self.probe_canvas.grid(row=1, column=0, sticky="nsew")
        self.probe_attach_button = ttk.Button(
            self.probe_canvas,
            text="Open…",
            command=self._attach_probe_geometry,
        )
        self.spatial_status_label = ttk.Label(
            self.probe_section,
            text="",
            style="SidebarMuted.TLabel",
            wraplength=240,
            justify="left",
        )
        self.spatial_status_label.grid(row=2, column=0, sticky="ew", pady=(5, 10))
        row += 1

        self.waveform_host = ttk.Frame(
            parent,
            style="Sidebar.TFrame",
        )
        self.waveform_host.grid(row=row, column=0, sticky="nsew", pady=(8, 0))
        self.waveform_host.columnconfigure(0, weight=1)
        self.waveform_host.rowconfigure(0, weight=1)
        self._waveform_section_row = row

    def _build_document_commands(self, toolbar: ttk.Frame) -> None:
        styles = self.workspace_styles
        if self._mac_workspace:
            self.sidebar_collapsed_rail = ttk.Frame(toolbar, style=styles.toolbar)
            self.sidebar_collapsed_rail.grid(row=0, column=0, sticky="w", padx=(0, 9))
            self.probe_fold_button = ttk.Button(
                self.sidebar_collapsed_rail, image=self._pane_icons["leading"],
                text="Hide sidebar", style=styles.toolbutton, command=self._toggle_probe_collapsed,
            )
            self.probe_fold_button.grid(row=0, column=0)
            ttk.Label(toolbar, text="Unit", style=styles.toolbar_label).grid(
                row=0, column=2, padx=(3, 8)
            )
        first = 3 if self._mac_workspace else 0
        toolbar.columnconfigure(first + 4, weight=1)
        self.previous_unit_button = ttk.Button(
            toolbar,
            image=self._pane_icons["previous"], text="Previous unit" if self._mac_workspace else "Prev",
            width=0 if self._mac_workspace else 4, style=styles.toolbutton,
            command=lambda: self._step_unit(-1),
        )
        self.previous_unit_button.grid(row=0, column=first, padx=(0, 4))
        self.unit_combo = ttk.Combobox(toolbar, state="readonly", style=styles.combo, width=19 if self._mac_workspace else 22)
        self.unit_combo.grid(row=0, column=first + 1, sticky="w")
        self.next_unit_button = ttk.Button(
            toolbar,
            image=self._pane_icons["next"], text="Next unit" if self._mac_workspace else "Next",
            width=0 if self._mac_workspace else 4, style=styles.toolbutton,
            command=lambda: self._step_unit(1),
        )
        self.next_unit_button.grid(row=0, column=first + 2, padx=(4, 0))
        self.addon_toolbar = ttk.Frame(toolbar, style=styles.toolbar)
        self.addon_toolbar.grid(row=0, column=first + 3, sticky="w")
        self.basic_sync_button = ttk.Button(
            self.addon_toolbar, text="Sync all windows", style=styles.toolbutton,
            command=self._toggle_basic_sync,
        )
        self.addon_toolbar_buttons = {}

        # Kept as a data-bearing widget for the update path; the unit picker
        # already exposes the same context, so repeating it would add chrome.
        self.header_label = ttk.Label(toolbar, text="", style="Status.TLabel")
        self.open_toolbar_button = ttk.Button(
            toolbar,
            text="Open…", style=styles.toolbutton, **symbol_options(toolbar, "folder", 15),
            command=self._open_json,
        )
        self.open_toolbar_button.grid(row=0, column=first + 5, padx=(8, 4))
        self.export_toolbar_button = ttk.Button(
            toolbar,
            text="Export…", style=styles.toolbutton, **symbol_options(toolbar, "square.and.arrow.up", 15),
            command=self._open_figure_exporter,
        )
        self.export_toolbar_button.grid(row=0, column=first + 6)

        if self._mac_workspace:
            ttk.Button(toolbar, text="Inspector", image=self._pane_icons["trailing"], compound="left",
                       style=styles.toolbutton, command=self._show_inspector).grid(row=0, column=first + 8)

    def _build_main(self, parent: ttk.Frame) -> None:
        if not self._mac_workspace:
            toolbar = ttk.Frame(parent, style=self.workspace_styles.toolbar, padding=(14, 6))
            toolbar.grid(row=0, column=0, sticky="ew")
            self._build_document_commands(toolbar)

        self._build_plot_controls(parent)

        self.notebook = ttk.Notebook(parent, style="Workspace.TNotebook" if self._mac_workspace else "TNotebook")
        self.notebook.grid(row=2, column=0, sticky="nsew")

        self.file_labels_label = ttk.Label(parent, style="Status.TLabel", anchor="w",
                                           padding=(10, 3), width=1)
        self.file_labels_label.grid(row=3, column=0, sticky="ew")
        self.file_labels_label.grid_remove()
        self._file_label_sources = None

        status_bar = ttk.Frame(parent)
        status_bar.grid(row=4, column=0, sticky="ew")
        status_bar.columnconfigure(0, weight=1)
        self.status_label = ttk.Label(
            status_bar,
            text="",
            style="Status.TLabel",
            anchor="w",
            padding=(10, 4),
        )
        self.status_label.grid(row=0, column=0, sticky="ew")
        self.unit_cache_frame = ttk.Frame(status_bar, padding=(8, 2))
        self.unit_cache_frame.grid(row=0, column=1, sticky="e")
        self.unit_cache_label = ttk.Label(self.unit_cache_frame, style="Status.TLabel")
        self.unit_cache_label.grid(row=0, column=0, padx=(0, 8))
        self.unit_cache_progress = ttk.Progressbar(
            self.unit_cache_frame, mode="determinate", length=100,
        )
        self.unit_cache_progress.grid(row=0, column=1)
        self.unit_cache_retry = ttk.Button(
            self.unit_cache_frame, text="Retry", command=self._retry_unit_cache,
        )
        self.unit_cache_retry.grid(row=0, column=2, padx=(6, 0))
        self.unit_cache_retry.grid_remove()
        self.unit_cache_frame.grid_remove()

        self.reload_frame = ttk.Frame(status_bar, padding=(8, 2))
        self.reload_frame.grid(row=0, column=2, sticky="e")
        self.reload_label = ttk.Label(self.reload_frame, style="Status.TLabel")
        self.reload_label.grid(row=0, column=0, padx=(0, 8))
        self.reload_progress = ttk.Progressbar(self.reload_frame, length=120)
        self.reload_progress.grid(row=0, column=1)
        self.reload_frame.grid_remove()

        self.canvases: dict[str, tk.Canvas] = {}
        self._tab_keys = {}
        for key, title in (
            ("rf", "RF"),
            ("delay", "Delay / RGB"),
            ("timeline", "Timeline"),
        ):
            frame = ttk.Frame(self.notebook)
            frame.columnconfigure(0, weight=1)
            frame.rowconfigure(0, weight=1)
            if key == "rf":
                self.rf_tab_frame = frame
                self.rf_split_container = ttk.Frame(self.notebook)
                self.rf_split_container.grid(in_=frame, row=0, column=0, sticky="nsew")
                self._rf_split_responsive_stacked = False
                self.rf_split_container.bind(
                    "<Configure>",
                    self._on_rf_split_configure,
                    add="+",
                )
                self.rf_map_pane = ttk.Frame(
                    self.rf_split_container,
                    style="Panel.TFrame",
                )
                self.rf_map_pane.columnconfigure(0, weight=1)
                self.rf_map_pane.rowconfigure(1, weight=1)
                rf_header = ttk.Frame(
                    self.rf_map_pane,
                    style="Panel.TFrame",
                    padding=(12, 6),
                )
                self.rf_map_header = rf_header
                rf_header.configure(height=52)
                rf_header.grid_propagate(False)
                rf_header.rowconfigure(0, weight=1)
                rf_header.grid(row=0, column=0, sticky="ew")
                rf_header.columnconfigure(0, weight=1)
                self.rf_map_caption = ttk.Frame(rf_header, style="Panel.TFrame")
                self.rf_map_caption.grid(row=0, column=0, sticky="w")
                if self._mac_workspace:
                    ttk.Label(self.rf_map_caption, text="Receptive field", style="PlotTitle.TLabel").grid(
                        row=0, column=0, sticky="w"
                    )
                self.rf_map_subtitle_label = ttk.Label(
                    self.rf_map_caption,
                    text="",
                    style="Muted.TLabel",
                    font=("TkDefaultFont", 10),
                )
                self.rf_map_subtitle_label.grid(
                    row=1, column=0, sticky="w"
                )
                canvas = tk.Canvas(
                    self.rf_map_pane,
                    background="#ffffff",
                    highlightthickness=0,
                )
                canvas.grid(row=1, column=0, sticky="nsew")

                self.tuning_curve_pane = ttk.Frame(
                    self.rf_split_container,
                    style="Panel.TFrame",
                )
                self.tuning_curve_pane.columnconfigure(0, weight=1)
                self.tuning_curve_section = ttk.Frame(
                    self.tuning_curve_pane,
                    style="Panel.TFrame",
                )
                self.tuning_curve_section.columnconfigure(0, weight=1)
                self.tuning_curve_section.rowconfigure(1, weight=1, minsize=180)
                tuning_header = ttk.Frame(
                    self.tuning_curve_section,
                    style="Panel.TFrame",
                    padding=(12, 9),
                )
                tuning_header.grid(row=0, column=0, sticky="ew")
                tuning_header.columnconfigure(0, weight=1)
                ttk.Label(
                    tuning_header,
                    text="HD tuning curve" if self._mac_workspace else "HD Tuning Curve",
                    style="PlotTitle.TLabel" if self._mac_workspace else "Title.TLabel",
                ).grid(row=0, column=0, sticky="w")
                self.tuning_cluster_label = ttk.Label(
                    tuning_header,
                    text="",
                    style="Muted.TLabel",
                    font=("TkDefaultFont", 10),
                )
                self.tuning_cluster_label.grid(
                    row=1, column=0, sticky="w", pady=(2, 0)
                )
                self.tuning_cluster_label.grid_remove()
                self.tuning_hd_class_label = ttk.Label(
                    tuning_header,
                    text="",
                    style="Panel.TLabel",
                    width=2,
                    anchor="center",
                )
                self.tuning_hd_class_label.grid(
                    row=0,
                    column=1,
                    sticky="e",
                    padx=(6, 4),
                )
                self.tuning_hd_class_label.grid_remove()
                self.tuning_provenance_button = ttk.Button(
                    tuning_header,
                    text="Info",
                    width=4,
                    command=self._show_tuning_provenance,
                )
                self.tuning_provenance_button.grid(
                    row=0,
                    column=2,
                    sticky="e",
                    padx=(4, 4),
                )
                self.tuning_provenance_button.grid_remove()
                self.tuning_fold_button = ttk.Button(
                    tuning_header,
                    image=self._pane_icons["trailing"],
                    text="Collapse HD tuning curve" if self._mac_workspace else "Hide HD",
                    width=2 if self._mac_workspace else 0,
                    command=self._toggle_tuning_collapsed,
                )
                self.tuning_fold_button.grid(row=0, column=3, sticky="e")
                self.tuning_curve_canvas = tk.Canvas(
                    self.tuning_curve_section,
                    background="#ffffff",
                    highlightthickness=0,
                )
                self.tuning_curve_canvas.grid(row=1, column=0, sticky="nsew")
                self.tuning_attach_button = ttk.Button(
                    self.tuning_curve_canvas,
                    text="Open…",
                    command=self._attach_tuning_curve,
                )
                self.tuning_curve_status_label = ttk.Label(
                    self.tuning_curve_section,
                    text="",
                    style="Muted.TLabel",
                    wraplength=360,
                    justify="left",
                )

                self.inspector_window = RFInspector(self)
                self.unit_info_pane = self.inspector_window.selection
                self.unit_stats_label = self.inspector_window.unit_label
                self.cell_label = self.inspector_window.response_label

                self.waveform_pane = ttk.Frame(
                    self.waveform_host,
                    style="Sidebar.TFrame",
                )
                self.waveform_pane.columnconfigure(0, weight=1)
                self.waveform_pane.rowconfigure(1, weight=1)
                waveform_header = ttk.Frame(
                    self.waveform_pane,
                    style="Sidebar.TFrame",
                    padding=(0, 4),
                )
                waveform_header.grid(row=0, column=0, sticky="ew")
                waveform_header.columnconfigure(1, weight=1)
                ttk.Label(
                    waveform_header,
                    text="Waveform",
                    style="SidebarTitle.TLabel",
                ).grid(row=0, column=0, sticky="w")
                self.waveform_subtitle_label = ttk.Label(
                    waveform_header,
                    text="",
                    style="SidebarMuted.TLabel",
                    font=("TkDefaultFont", 8),
                    justify="left",
                )
                self.waveform_subtitle_label.grid(
                    row=0, column=1, sticky="e", padx=(8, 0)
                )
                self.waveform_canvas = tk.Canvas(
                    self.waveform_pane,
                    background="#ffffff",
                    highlightthickness=1,
                    highlightbackground="#d7d9de",
                    height=220,
                )
                self.waveform_canvas.grid(row=1, column=0, sticky="nsew")
                self.canvases["waveform"] = self.waveform_canvas
                self.tuning_collapsed_rail = ttk.Frame(
                    self.tuning_curve_pane,
                    style="Panel.TFrame",
                    padding=(4, 6),
                )
                self.tuning_collapsed_rail.columnconfigure(0, weight=1)
                self.tuning_restore_button = ttk.Button(
                    self.tuning_collapsed_rail,
                    image=self._pane_icons["trailing"],
                    text="Restore HD tuning curve" if self._mac_workspace else "Show HD",
                    width=2 if self._mac_workspace else 0,
                    command=self._toggle_tuning_collapsed,
                )
                self.tuning_restore_button.grid(row=0, column=0, sticky="ne")
                self._sync_auxiliary_sections()
                self._layout_rf_and_tuning()
            else:
                canvas = tk.Canvas(frame, background="#ffffff", highlightthickness=0)
                canvas.grid(row=0, column=0, sticky="nsew")
            if key == "timeline":
                frame.columnconfigure(1, weight=0)
                self.timeline_scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self._timeline_yview)
                self.timeline_scrollbar.grid(row=0, column=1, sticky="ns")
                canvas.configure(yscrollcommand=self._timeline_scroll_set)
            self.notebook.add(frame, text=title)
            self.canvases[key] = canvas
            self._tab_keys[str(frame)] = key

        self.results_pane = RFResultsPane(
            self.notebook, self.data, controls_parent=self.rf_map_header,
            on_change=self._on_saved_results_changed,
            on_reload=self._reload_current_document,
            layout_pattern=self.settings.rf_result_layout_pattern,
        )
        self.notebook.add(self.results_pane, text=VIEWER_TABS["results"])
        self._tab_keys[str(self.results_pane)] = "results"

    def _build_waveform_zoom_overlay(self) -> None:
        """Build the reversible in-window waveform enlargement layer."""

        self._waveform_zoomed = False
        overlay = ttk.Frame(
            self,
            style="Panel.TFrame",
            padding=(24, 18),
        )
        overlay.columnconfigure(0, weight=1)
        overlay.rowconfigure(1, weight=1)

        header = ttk.Frame(overlay, style="Panel.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        header.columnconfigure(1, weight=1)
        ttk.Label(
            header,
            text="Waveform",
            style="Title.TLabel",
        ).grid(row=0, column=0, sticky="w")
        self.waveform_zoom_subtitle_label = ttk.Label(
            header,
            text="",
            style="Muted.TLabel",
            font=("TkDefaultFont", 10),
            justify="left",
        )
        self.waveform_zoom_subtitle_label.grid(
            row=0,
            column=1,
            sticky="w",
            padx=(12, 0),
        )
        self.waveform_zoom_done_button = ttk.Button(
            header,
            text="Done",
            command=self._close_waveform_zoom,
        )
        self.waveform_zoom_done_button.grid(
            row=0,
            column=2,
            sticky="e",
        )
        self.waveform_zoom_canvas = tk.Canvas(
            overlay,
            background="#ffffff",
            highlightthickness=1,
            highlightbackground="#d7d9de",
            takefocus=True,
        )
        self.waveform_zoom_canvas.grid(row=1, column=0, sticky="nsew")
        self.waveform_zoom_overlay = overlay

    def _on_unit_info_pane_configure(self, event: tk.Event) -> None:
        wraplength = max(160, int(event.width) - 24)
        for label in (self.unit_stats_label, self.cell_label):
            if int(float(label.cget("wraplength"))) != wraplength:
                label.configure(wraplength=wraplength)

    def _sync_auxiliary_sections(self) -> None:
        """Place waveform in the sidebar and both inspectors below tuning."""

        if not hasattr(self, "tuning_curve_section"):
            return
        tuning_visible = bool(self.show_tuning_curve_var.get())
        tuning_collapsed = bool(self.tuning_collapsed_var.get())
        waveform_visible = self._waveform_companion_visible()
        self.tuning_curve_section.grid_remove()
        self.tuning_collapsed_rail.grid_remove()
        self.waveform_pane.grid_remove()
        self.waveform_host.grid_remove()
        self.tuning_curve_pane.rowconfigure(0, weight=0, minsize=0)
        self.sidebar_frame.rowconfigure(
            self._waveform_section_row,
            weight=0,
            minsize=0,
        )

        self.tuning_curve_pane.rowconfigure(0, weight=1)
        if tuning_visible and tuning_collapsed:
            self.tuning_collapsed_rail.grid(row=0, column=0, sticky="nsew")
            self.tuning_restore_button.configure(
                image=self._pane_icons["trailing"],
                text="Restore HD tuning curve" if self._mac_workspace else "Show HD",
            )
        elif tuning_visible:
            self.tuning_curve_section.grid(row=0, column=0, sticky="nsew")
            self.tuning_fold_button.grid()
        if waveform_visible:
            self.waveform_host.grid()
            self.waveform_pane.grid(row=0, column=0, sticky="nsew")
            self.sidebar_frame.rowconfigure(
                self._waveform_section_row,
                weight=0,
                minsize=260,
            )

    def _layout_rf_and_tuning(self) -> None:
        """Keep the same map and companion viewport on both spatial tabs."""
        if not hasattr(self, "rf_split_container"):
            return
        container = self.rf_split_container
        self.rf_map_pane.grid_forget()
        self.tuning_curve_pane.grid_forget()
        for index in range(2):
            container.columnconfigure(index, weight=0, uniform="", minsize=0)
            container.rowconfigure(index, weight=0, uniform="", minsize=0)
        visible = self.show_tuning_curve_var.get()
        expanded = visible and not self.tuning_collapsed_var.get()
        stacked = expanded and self.tuning_layout_var.get() == "Stacked"
        self.rf_map_pane.grid(row=0, column=0, sticky="nsew")
        container.columnconfigure(0, weight=5)
        container.rowconfigure(0, weight=5)
        if stacked:
            self.tuning_curve_pane.grid(row=1, column=0, sticky="nsew", pady=(1, 0))
            container.rowconfigure(1, weight=3, minsize=240)
        elif visible:
            self.tuning_curve_pane.grid(row=0, column=1, sticky="nsew", padx=(1, 0))
            if expanded:
                weight = self._responsive_auxiliary_column_weight(container.winfo_width())
                container.columnconfigure(0, weight=5, uniform="rf-hd-columns")
                container.columnconfigure(1, weight=weight, uniform="rf-hd-columns", minsize=220)
        self.tuning_fold_button.configure(
            image=self._pane_icons["bottom" if stacked else "trailing"],
            text="Collapse HD tuning curve" if self._mac_workspace else "Hide HD",
        )

    def _should_responsively_stack_auxiliary(self, width: int) -> bool:
        # Preserve the user-selected companion arrangement during resizing.
        return False

    def _responsive_auxiliary_column_weight(self, width: int) -> int:
        if (
            not self.show_tuning_curve_var.get()
            or self.tuning_collapsed_var.get()
        ):
            return 1
        if (
            self.show_tuning_curve_var.get()
            and int(width) < 1050
        ):
            return 3
        return 2

    def _on_rf_split_configure(self, event: tk.Event) -> None:
        # At narrow window widths a side-by-side HD pane would be smaller than
        # its scientific axes. Switch arrangement without changing the saved
        # user preference, then restore it when space returns.
        responsive_stacked = self._should_responsively_stack_auxiliary(
            int(event.width)
        )
        auxiliary_weight = self._responsive_auxiliary_column_weight(
            int(event.width)
        )
        if (
            responsive_stacked
            == getattr(self, "_rf_split_responsive_stacked", False)
            and auxiliary_weight
            == getattr(self, "_rf_split_auxiliary_weight", 2)
        ):
            return
        self._rf_split_responsive_stacked = responsive_stacked
        self._rf_split_auxiliary_weight = auxiliary_weight
        self._layout_rf_and_tuning()

    def _toggle_probe_collapsed(self) -> None:
        self._sidebar_auto_visibility = False
        self.probe_collapsed_var.set(not self.probe_collapsed_var.get())
        self._sync_sidebar_companions()
        self._sync_probe_collapsed_state()

    def _waveform_companion_visible(self) -> bool:
        if not self.show_waveform_var.get():
            return False
        if self.waveform_payload is not None:
            return True
        # A malformed companion still needs its existing diagnostic pane.
        return self._waveform_error is not None and self._waveform_error not in {
            "No waveform",
            "No companion data/waveform/Probe*/manifest.json was found for this RF dataset.",
        }

    def _addon_document(self):
        return document_snapshot(self.data, self.probe_geometry or self.data._probe_geometry)

    def _refresh_file_labels(self, *, force=False):
        if not self._viewer_ready:
            return
        sources = (id(self.data), id(self.probe_geometry or self.data._probe_geometry),
                   id(self.data._waveform_store))
        if not force and sources == self._file_label_sources:
            return
        self._file_label_sources = sources
        runtime = self._app_root._rfm_application.addon_runtime
        labels = runtime.file_labels(self._addon_document()) if runtime.has_label_providers else ()
        self.file_labels = labels
        self.file_labels_label.configure(text="  ·  ".join(labels))
        if labels:
            self.file_labels_label.grid()
        else:
            self.file_labels_label.grid_remove()

    def _sync_sidebar_companions(self) -> None:
        if not hasattr(self, "probe_section"):
            return
        self._refresh_file_labels()
        probe_available = bool(
            self.show_probe_layout_var.get() and self.probe_geometry is not None
        )
        waveform_available = self._waveform_companion_visible()
        if self._sidebar_auto_visibility:
            self.probe_collapsed_var.set(not (probe_available or waveform_available))
        manually_expanded = (
            not self._sidebar_auto_visibility and not self.probe_collapsed_var.get()
        )
        probe_visible = bool(
            self.show_probe_layout_var.get() and (probe_available or manually_expanded)
        )
        state = (probe_visible, waveform_available, bool(self.probe_collapsed_var.get()))
        if state == self._sidebar_companion_state:
            return
        self._sidebar_companion_state = state
        if probe_visible:
            self.probe_section.grid()
        else:
            self.probe_section.grid_remove()
            self.sidebar_frame.rowconfigure(self._probe_section_row, weight=0)
        self._sync_auxiliary_sections()
        self._sync_probe_collapsed_state(schedule_redraw=False)
        if self._viewer_ready:
            # The new sidebar width takes effect after Tk's geometry pass.
            self._schedule_redraw()

    def _sync_probe_collapsed_state(self, *, schedule_redraw: bool = True) -> None:
        if not hasattr(self, "probe_canvas"):
            return
        collapsed = bool(self.probe_collapsed_var.get())
        self.probe_fold_button.configure(
            image=self._pane_icons["leading"],
            text="Show sidebar" if self._mac_workspace and collapsed else "Hide sidebar",
        )
        if collapsed:
            self.sidebar_panel.grid_remove()
            self.sidebar_collapsed_rail.grid()
        else:
            if not self._mac_workspace:
                self.sidebar_collapsed_rail.grid_remove()
            self.sidebar_panel.grid()
            if schedule_redraw and self._viewer_ready:
                self._schedule_optional_redraw("probe")

    def _toggle_tuning_collapsed(self) -> None:
        self._tuning_auto_visibility = False
        self.tuning_collapsed_var.set(not self.tuning_collapsed_var.get())
        self._sync_tuning_collapsed_state()

    def _sync_tuning_collapsed_state(self, *, schedule_redraw: bool = True) -> None:
        if not hasattr(self, "tuning_curve_canvas"):
            return
        if self._tuning_auto_visibility:
            self.tuning_collapsed_var.set(
                self.tuning_curve_data is None and self._tuning_curve_error is None
            )
        collapsed = bool(self.tuning_collapsed_var.get())
        self._sync_auxiliary_sections()
        self._layout_rf_and_tuning()
        if (
            not collapsed
            and schedule_redraw
            and self._viewer_ready
        ):
            if self.show_tuning_curve_var.get():
                self._schedule_optional_redraw("tuning")

    def _build_plot_controls(self, parent: ttk.Frame) -> None:
        compact = self._mac_workspace
        styles = self.workspace_styles
        label_style = styles.caption
        controls = ttk.Frame(parent, style=styles.surface, padding=(14, 7))
        controls.grid(row=1, column=0, sticky="ew")
        controls.columnconfigure(7, weight=1)
        self.plot_controls_frame = controls
        controls.bind("<Configure>", lambda _event: self._sync_context_controls())

        ttk.Label(controls, text="Metric", style=label_style).grid(
            row=0, column=0, sticky="w", padx=(0, 6)
        )
        self.value_mode_combo = ttk.Combobox(
            controls,
            state="readonly",
            values=tuple(mode for mode in VALUE_MODES if self.data.supports_value_mode(mode)),
            textvariable=self.value_mode_var,
            width=18, style=styles.combo,
        )
        self.value_mode_combo.grid(row=0, column=1, sticky="w", padx=(0, 16))

        ttk.Label(controls, text="Time bin", style=label_style).grid(
            row=0, column=3, sticky="w", padx=(0, 6)
        )
        self.time_res_spin = ttk.Spinbox(
            controls,
            from_=self._base_bin_ms(),
            to=self._total_time_ms(),
            increment=self._base_bin_ms(), style=styles.spin,
            width=5 if compact else 6,
            textvariable=self.time_res_ms_var,
            command=self._on_time_resolution_changed,
        )
        self.time_res_spin.grid(row=0, column=4, sticky="w")
        ttk.Label(controls, text="ms", style=label_style).grid(
            row=0, column=5, sticky="w", padx=(4, 12)
        )

        range_controls = ttk.Frame(controls, style=styles.surface)
        range_controls.grid(row=0, column=7, sticky="w")
        self.range_controls_frame = range_controls

        ttk.Label(range_controls, text="RF window", style=label_style).grid(
            row=0,
            column=0,
            sticky="w",
            padx=(0, 6),
        )
        self.range_start_spin = ttk.Spinbox(
            range_controls,
            from_=self._time_axis_start_ms(),
            to=self._time_axis_end_ms(),
            increment=self._base_bin_ms(), style=styles.spin,
            width=5 if compact else 6,
            textvariable=self.range_start_ms_var,
            command=self._on_range_changed,
        )
        self.range_open_label = ttk.Label(range_controls, text="(", style=label_style)
        self.range_open_label.grid(row=0, column=1)
        self.range_start_spin.grid(row=0, column=2, sticky="w")
        self.range_start_unit_label = ttk.Label(range_controls, text="ms", style=label_style)
        self.range_start_unit_label.grid(row=0, column=3, padx=(4, 0))
        ttk.Label(range_controls, text="–", style=label_style).grid(
            row=0, column=4, padx=5
        )
        self.range_end_spin = ttk.Spinbox(
            range_controls,
            from_=self._time_axis_start_ms(),
            to=self._time_axis_end_ms(),
            increment=self._base_bin_ms(), style=styles.spin,
            width=5 if compact else 6,
            textvariable=self.range_end_ms_var,
            command=self._on_range_changed,
        )
        self.range_end_spin.grid(row=0, column=5, sticky="w")
        self.range_end_unit_label = ttk.Label(range_controls, text="ms", style=label_style)
        self.range_end_unit_label.grid(row=0, column=6, sticky="w", padx=(4, 8))

        self.subtract_controls_frame = ttk.Frame(range_controls, style=styles.surface)
        self.subtract_controls_frame.grid(row=0, column=7, sticky="w")
        ttk.Label(self.subtract_controls_frame, text="− (", style=label_style).grid(
            row=0, column=0, padx=(0, 4)
        )
        self.subtract_start_spin = ttk.Spinbox(
            self.subtract_controls_frame,
            from_=self._time_axis_start_ms(),
            to=self._time_axis_end_ms(),
            increment=self._base_bin_ms(), style=styles.spin,
            width=5 if compact else 6,
            textvariable=self.subtract_start_ms_var,
            command=self._on_range_changed,
        )
        self.subtract_start_spin.grid(row=0, column=1)
        ttk.Label(self.subtract_controls_frame, text="ms –", style=label_style).grid(
            row=0, column=2, padx=4
        )
        self.subtract_end_spin = ttk.Spinbox(
            self.subtract_controls_frame,
            from_=self._time_axis_start_ms(),
            to=self._time_axis_end_ms(),
            increment=self._base_bin_ms(), style=styles.spin,
            width=5 if compact else 6,
            textvariable=self.subtract_end_ms_var,
            command=self._on_range_changed,
        )
        self.subtract_end_spin.grid(row=0, column=3)
        ttk.Label(self.subtract_controls_frame, text="ms)", style=label_style).grid(
            row=0, column=4, padx=(4, 8)
        )

        self.reset_plot_range_button = ttk.Button(
            range_controls,
            text="Reset", style=styles.metric_button,
            command=self._reset_plot_range,
        )
        self.reset_plot_range_button.grid(row=0, column=8, sticky="w")

        self.delay_controls_frame = ttk.Frame(controls, style=styles.surface)
        self.rgb_mode_toggle = ttk.Checkbutton(
            self.delay_controls_frame,
            text="RGB composite",
            variable=self.rgb_mode_var,
            command=self._on_control_changed,
        )
        self.rgb_mode_toggle.grid(row=0, column=0, sticky="w")

        self.timeline_context_frame = ttk.Frame(controls, style=styles.surface)
        ttk.Label(
            self.timeline_context_frame,
            text="Full timeline",
            style=label_style,
        ).grid(row=0, column=0, sticky="w")

        self.display_toggle_button = ttk.Button(
            controls,
            text="Display", style=styles.metric_button, **symbol_options(controls, "slider.horizontal.3", 14),
            command=self._toggle_display_controls,
        )
        self.display_toggle_button.grid(row=0, column=8, sticky="e", padx=(10, 0))
        self.display_controls_frame = ttk.Frame(controls, style=styles.surface)
        display = self.display_controls_frame
        for column in (1, 3, 5):
            display.columnconfigure(column, weight=1)

        ttk.Label(display, text="X bins", style=label_style).grid(row=0, column=0, sticky="w")
        self.x_bins_spin = ttk.Spinbox(
            display,
            from_=1,
            to=self.data.n_x,
            increment=1, style=styles.spin,
            width=6 if compact else 8,
            textvariable=self.x_bins_var,
            command=self._on_control_changed,
        )
        self.x_bins_spin.grid(row=0, column=1, sticky="w", padx=(6, 18))
        ttk.Label(display, text="Y bins", style=label_style).grid(row=0, column=2, sticky="w")
        self.y_bins_spin = ttk.Spinbox(
            display,
            from_=1,
            to=self.data.n_y,
            increment=1, style=styles.spin,
            width=6 if compact else 8,
            textvariable=self.y_bins_var,
            command=self._on_control_changed,
        )
        self.y_bins_spin.grid(row=0, column=3, sticky="w", padx=(6, 18))
        ttk.Label(display, text="Smooth", style=label_style).grid(row=0, column=4, sticky="w")
        self.smooth_spin = ttk.Spinbox(
            display,
            from_=0,
            to=3,
            increment=1, style=styles.spin,
            width=6 if compact else 8,
            textvariable=self.smooth_radius_var,
            command=self._on_control_changed,
        )
        self.smooth_spin.grid(row=0, column=5, sticky="w", padx=(6, 18))

        ttk.Label(display, text="Palette", style=label_style).grid(
            row=1, column=0, sticky="w", pady=(8, 0)
        )
        ttk.Combobox(
            display,
            state="readonly",
            values=PALETTES, style=styles.combo,
            textvariable=self.palette_var,
            width=12,
        ).grid(row=1, column=1, sticky="w", padx=(6, 18), pady=(8, 0))
        ttk.Label(display, text="Polar radius", style=label_style).grid(
            row=1, column=2, sticky="w", pady=(8, 0)
        )
        ttk.Combobox(
            display,
            state="readonly",
            values=POLAR_RADIUS_MODES, style=styles.combo,
            textvariable=self.polar_radius_var,
            width=18,
        ).grid(row=1, column=3, sticky="w", padx=(6, 18), pady=(8, 0))
        self.polar_layout_toggle = ttk.Checkbutton(
            display,
            text="Polar layout",
            variable=self.polar_layout_var,
            command=self._on_spatial_format_changed,
        )
        self.polar_layout_toggle.grid(row=1, column=4, sticky="w", pady=(8, 0))
        self.rf_result_overlay_toggle = ttk.Checkbutton(
            display, text="RF overlap", variable=self.rf_result_overlay_enabled_var,
            command=self._on_rf_result_overlays_changed,
        )
        self.rf_result_overlay_toggle.grid(
            row=2, column=0, sticky="w", pady=(8, 0)
        )
        overlays = ttk.Frame(display, style=styles.surface)
        overlays.grid(row=2, column=1, columnspan=4, sticky="w", padx=(6, 0), pady=(8, 0))
        self.rf_result_overlay_checks = {}
        for column, (layer, variable) in enumerate(self.rf_result_overlay_vars.items()):
            polarity, dimension = layer.split("_")
            check = ttk.Checkbutton(
                overlays, text=f"{polarity.title()} {dimension.upper()}", variable=variable,
                command=self._on_rf_result_overlays_changed,
            )
            check.grid(row=0, column=column, sticky="w", padx=(0, 12))
            self.rf_result_overlay_checks[layer] = check
        self.rate_notice_label = ttk.Label(
            controls,
            text="Showing spike count as Hz is unavailable.",
            style=styles.caption,
        )

    def _wire_events(self) -> None:
        self.unit_combo.bind("<<ComboboxSelected>>", self._on_unit_selected)
        self.value_mode_combo.bind("<<ComboboxSelected>>", self._on_value_mode_changed)
        for spin in (
            self.range_start_spin, self.range_end_spin,
            self.subtract_start_spin, self.subtract_end_spin,
        ):
            spin.bind("<Return>", self._on_range_changed)
            spin.bind("<FocusOut>", self._on_range_changed)
        self.time_res_spin.bind("<Return>", self._on_time_resolution_changed)
        self.time_res_spin.bind("<FocusOut>", self._on_time_resolution_changed)
        self.x_bins_spin.bind("<Return>", self._on_control_changed)
        self.y_bins_spin.bind("<Return>", self._on_control_changed)
        self.smooth_spin.bind("<Return>", self._on_control_changed)
        self.x_bins_spin.bind("<FocusOut>", self._on_control_changed)
        self.y_bins_spin.bind("<FocusOut>", self._on_control_changed)
        self.smooth_spin.bind("<FocusOut>", self._on_control_changed)
        self.palette_var.trace_add("write", lambda *_: self._on_control_changed())
        self.polar_radius_var.trace_add("write", lambda *_: self._on_control_changed())
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.bind("<Button-1>", self._focus_clicked_viewer_control, add="+")
        navigation_shortcuts = (
            ("<Left>", self._step_unit, (-1,)),
            ("<Right>", self._step_unit, (1,)),
            ("<bracketleft>", self._step_unit, (-1,)),
            ("<bracketright>", self._step_unit, (1,)),
            ("<Up>", self._step_timeline_bin, (-1,)),
            ("<Down>", self._step_timeline_bin, (1,)),
            ("<less>", self._step_time_resolution, (1.0,)),
            ("<Shift-comma>", self._step_time_resolution, (1.0,)),
            ("<greater>", self._step_time_resolution, (-1.0,)),
            ("<Shift-period>", self._step_time_resolution, (-1.0,)),
            ("<KeyPress-f>", self._toggle_flip_y, ()),
            ("<KeyPress-F>", self._toggle_flip_y, ()),
            ("<KeyPress-p>", self._toggle_polar_layout, ()),
            ("<KeyPress-P>", self._toggle_polar_layout, ()),
            ("<Shift-KeyPress-p>", self._cycle_palette, ()),
            ("<Shift-KeyPress-P>", self._cycle_palette, ()),
            ("<KeyPress-minus>", self._toggle_rf_subtraction, ()),
            ("<KeyPress-d>", self._toggle_display_controls, ()),
            ("<KeyPress-D>", self._toggle_display_controls, ()),
            ("<question>", self._show_shortcuts, ()),
        ) + tuple(
            (f"<KeyPress-{index + 1}>", self._select_tab, (index,))
            for index in range(len(VIEWER_TABS))
        ) + tuple(
            (f"<Shift-KeyPress-{keysym}>", self._toggle_rf_result_overlay, (layer,))
            for digit, shifted, layer in (
                ("1", "exclam", "excitatory_1d"), ("2", "at", "excitatory_2d"), ("0", "parenright", None),
            )
            for keysym in (digit, shifted)
        )
        for sequence, action, args in navigation_shortcuts:
            callback = lambda event, action=action, args=args: self._run_navigation_shortcut(
                event, action, *args,
            )
            self.bind(sequence, callback)
            # TNotebook consumes arrows (and on Aqua, letter traversal) before
            # the toplevel bindtag. Handle viewer shortcuts there first too.
            self.notebook.bind(sequence, callback)
        for widget in (
            self, self.notebook, self.waveform_zoom_canvas, self.waveform_zoom_done_button,
        ):
            widget.bind("<Escape>", self._on_escape_key)
        modifiers = ("Control", "Command") if sys.platform == "darwin" else ("Control",)
        for modifier in modifiers:
            for keysym in ("r", "R"):
                self.bind(f"<{modifier}-{keysym}>", self._reload_current_document)
            # CapsLock changes letter keysyms, including Shift+letter on Windows.
            for keysym in ("e", "E"):
                self.bind(f"<{modifier}-{keysym}>", lambda _event: self._open_figure_exporter())
                self.bind(f"<{modifier}-Shift-{keysym}>", lambda _event: self._export_current_matrix())
            for keysym in ("w", "W"):
                self.bind(f"<{modifier}-{keysym}>", lambda _event: self._close_window())
        self._bind_unit_filter_shortcut()
        for key, canvas in self.canvases.items():
            canvas.bind("<Configure>", self._schedule_redraw)
            canvas.bind("<Motion>", lambda event, k=key: self._on_canvas_motion(k, event))
            canvas.bind("<Button-1>", lambda event, k=key: self._on_canvas_click(k, event))
            canvas.bind("<Leave>", lambda _event: self._clear_hover())
        self.canvases["timeline"].bind("<MouseWheel>", self._on_timeline_mousewheel)
        if self.tk.call("info", "commands", "tk::PreciseScrollDeltas"):
            self.canvases["timeline"].bind(
                "<TouchpadScroll>", lambda event: self._on_timeline_mousewheel(event, precise=True),
            )
        self.canvases["timeline"].bind("<Button-4>", self._on_timeline_mousewheel)
        self.canvases["timeline"].bind("<Button-5>", self._on_timeline_mousewheel)
        self.probe_canvas.bind(
            "<Configure>", lambda _event: self._schedule_optional_redraw("probe")
        )
        self.probe_canvas.bind("<ButtonPress-1>", self._on_probe_press)
        self.probe_canvas.bind("<B1-Motion>", self._on_probe_drag)
        self.probe_canvas.bind("<ButtonRelease-1>", self._on_probe_release)
        self.probe_canvas.bind("<Motion>", self._on_probe_motion)
        self.probe_canvas.bind("<Leave>", lambda _event: self.probe_canvas.delete("hover"))
        self.tuning_curve_canvas.bind(
            "<Configure>", lambda _event: self._schedule_optional_redraw("tuning")
        )
        self.tuning_curve_canvas.bind("<Button-1>", self._on_tuning_curve_click)
        self.waveform_canvas.bind(
            "<Double-Button-1>",
            self._toggle_waveform_zoom,
            add="+",
        )
        self.waveform_zoom_canvas.bind(
            "<Double-Button-1>",
            self._toggle_waveform_zoom,
        )
        self.waveform_zoom_canvas.bind("<Configure>", self._schedule_redraw)
        self._install_optional_drop_targets()

    def _toggle_display_controls(self) -> None:
        expanded = not self.display_expanded_var.get()
        self.display_expanded_var.set(expanded)
        self._sync_display_controls()

    def _sync_display_controls(self) -> None:
        expanded = self.display_expanded_var.get()
        self.display_toggle_button.configure(
            text="Hide" if expanded else "Display"
        )
        self._view_menu.entryconfigure(
            self._display_options_menu_index,
            label="Hide Display Options" if expanded else "Show Display Options",
        )
        self._view_menu.entryconfigure(
            self._unit_filter_menu_index,
            label="Show Filtered Units" if self.settings.rf_filter_units_with_zero_bins
            else "Hide Units with Zero RF Bins",
        )
        if expanded:
            self.display_controls_frame.grid(
                row=2 if self._rf_range_uses_second_row() and self._active_tab_key() in {"rf", "results"} else 1,
                column=0, columnspan=9, sticky="ew", pady=(7, 0)
            )
        else:
            self.display_controls_frame.grid_remove()

    def _toggle_waveform_zoom(self, _event: object | None = None) -> str:
        if self._waveform_zoomed:
            self._close_waveform_zoom()
        else:
            self._open_waveform_zoom()
        return "break"

    def _open_waveform_zoom(self) -> None:
        if self._waveform_zoomed or not self.show_waveform_var.get():
            return
        self._waveform_zoomed = True
        self.waveform_zoom_overlay.place(
            x=0,
            y=0,
            relwidth=1.0,
            relheight=1.0,
        )
        self.waveform_zoom_overlay.tkraise()
        self._draw_waveform()
        self.after_idle(self.waveform_zoom_canvas.focus_set)

    def _close_waveform_zoom(self, *, refocus: bool = True) -> None:
        if not self._waveform_zoomed:
            return
        self._waveform_zoomed = False
        self.waveform_zoom_overlay.place_forget()
        # Aqua can unmap the overlay without repainting the canvases beneath it.
        # Restacking invalidates the parent window's backing store as well.
        self.waveform_zoom_overlay.lower()
        if refocus and self.waveform_canvas.winfo_ismapped():
            self.waveform_canvas.focus_set()

    def _handle_escape(self) -> None:
        if self._waveform_zoomed:
            self._close_waveform_zoom()
            return
        if self.spatial_region is not None:
            self._clear_spatial_filter()
        else:
            self._clear_timeline_selection()

    def _on_escape_key(self, event: tk.Event) -> str | None:
        # The enlarged waveform owns Escape even when an input retained focus.
        if self._waveform_zoomed:
            self._close_waveform_zoom()
            return "break"
        return self._run_navigation_shortcut(event, self._handle_escape)

    def _on_window_focus(self, _event: object | None = None) -> None:
        self._app_root._rfm_active_viewer = self

    def _focus_clicked_viewer_control(self, event: tk.Event) -> None:
        # Aqua controls need not take keyboard focus on click. Once the user
        # returns to a plot or button, stop treating keys as input-field edits.
        widget = event.widget
        if isinstance(widget, (tk.Canvas, ttk.Notebook, ttk.Button, ttk.Checkbutton, ttk.Radiobutton)):
            widget.focus_set()

    def _shortcut_uses_editing_widget(self, event: object) -> bool:
        widget = getattr(event, "widget", None)
        if isinstance(widget, ttk.Combobox) and widget.instate(("readonly", "!pressed")):
            # A closed picker cannot edit text, so view shortcuts still work
            # after choosing a unit or metric. Keep its navigation keys native.
            return getattr(event, "keysym", "") in {"Left", "Right", "Up", "Down", "Escape"}
        return isinstance(widget, (tk.Entry, tk.Text, ttk.Entry, ttk.Spinbox, ttk.Combobox))

    def _run_navigation_shortcut(
        self,
        event: object,
        action: Callable[..., object],
        *args: object,
    ) -> str | None:
        if self._shortcut_uses_editing_widget(event):
            return None
        # Tk also matches a plain-key binding when extra modifiers are held.
        # Leave Command/Control/Alt chords to their own bindings.
        windowing_system = self.tk.call("tk", "windowingsystem")
        if int(getattr(event, "state", 0) or 0) & command_modifier_mask(windowing_system):
            return None
        action(*args)
        return "break"

    def _select_tab(self, tab_index: int) -> None:
        if not hasattr(self, "notebook"):
            return
        tabs = tuple(
            tab for tab in self.notebook.tabs()
            if self.notebook.tab(tab, "state") != "hidden"
        )
        if 0 <= tab_index < len(tabs):
            self.notebook.select(tabs[tab_index])

    def _toggle_flip_y(self) -> None:
        self.flip_y_var.set(not self.flip_y_var.get())
        self._on_control_changed()

    def _bind_unit_filter_shortcut(self, target: tk.Misc | None = None) -> None:
        def toggle(_event: object) -> str:
            active = self._active_viewer()
            if active._viewer_ready:
                active._toggle_zero_bin_filter()
            return "break"

        # Aqua may report the period, its shifted keysym, or kana_fullstop
        # for the same physical key while a punctuation input method is active.
        target = self if target is None else target
        primary = "Command" if sys.platform == "darwin" else "Control"
        keysyms = ("period", "greater")
        if sys.platform == "darwin":
            keysyms += ("kana_fullstop",)
        for keysym in keysyms:
            target.bind(f"<{primary}-Shift-{keysym}>", toggle)

    def _toggle_zero_bin_filter(self) -> None:
        enabled = not self.settings.rf_filter_units_with_zero_bins
        defaults = replace(self._app_root._rfm_settings, rf_filter_units_with_zero_bins=enabled)
        try:
            save_viewer_settings(defaults, self._app_root._rfm_settings_path)
        except OSError as exc:
            messagebox.showerror("Could not save settings", str(exc), parent=self)
            return
        self._app_root._rfm_settings = defaults
        ready = self._ready_viewers()
        for window in ready:
            window.settings = replace(window.settings, rf_filter_units_with_zero_bins=enabled)
        settings_window = self._app_root._rfm_settings_window
        if settings_window is not None and settings_window.winfo_exists():
            settings_window.rf_filter_units_with_zero_bins_var.set(enabled)
        self._app_root._rfm_application.addon_runtime.event("units_changed", None)
        for window in ready:
            window._update_all()
            window._sync_unit_combo()
        self._publish_pairing_state_if_changed()

    def _toggle_rf_subtraction(self) -> None:
        self.rf_subtract_var.set(not self.rf_subtract_var.get())
        self._on_rf_mode_changed()

    def _on_rf_mode_changed(self) -> None:
        subtract = self.rf_subtract_var.get()
        if subtract != self._rf_controls_subtract:
            self._rf_mode_ranges[self._rf_controls_subtract] = self._selected_time_bounds_ms()
            first, last = self._rf_mode_ranges[subtract]
            self.range_start_ms_var.set(format_ms(first))
            self.range_end_ms_var.set(format_ms(last))
            self._rf_controls_subtract = subtract
        self._on_range_changed()

    def _reset_rf_window_defaults(self) -> None:
        settings = self.settings
        self._rf_mode_ranges = {
            False: (settings.rf_sum_start_ms, settings.rf_sum_end_ms),
            True: (settings.rf_difference_start_ms, settings.rf_difference_end_ms),
        }
        self._rf_controls_subtract = settings.rf_subtract
        self.rf_subtract_var.set(settings.rf_subtract)
        first, last = self._rf_mode_ranges[settings.rf_subtract]
        self.range_start_ms_var.set(format_ms(first))
        self.range_end_ms_var.set(format_ms(last))
        self.subtract_start_ms_var.set(format_ms(settings.rf_subtract_start_ms))
        self.subtract_end_ms_var.set(format_ms(settings.rf_subtract_end_ms))

    def _toggle_polar_layout(self) -> None:
        self.polar_layout_var.set(not self.polar_layout_var.get())
        self._on_spatial_format_changed()

    def _set_sync_overlay_stimulus(self, synced: bool) -> None:
        share_layers = "rf_overlay_layers" in self.settings.sync_fields
        stimulus = self.data.spatial_axes.overlay_stimulus if synced and share_layers else None
        if stimulus == self._sync_overlay_stimulus:
            return
        if synced and not share_layers:
            # Unchecking a shared control leaves each document at its current selection.
            self.settings = replace(self.settings, rf_result_overlay_layers=self._shown_rf_overlay_layers())
        self._sync_overlay_stimulus = stimulus
        self._sync_rf_overlay_checks()
        self._schedule_redraw()

    def _shown_rf_overlay_layers(self) -> tuple[str, ...]:
        return self.settings.overlay_layers_for(self._sync_overlay_stimulus)

    def _sync_rf_overlay_checks(self) -> None:
        layers = self._shown_rf_overlay_layers()
        for layer, variable in self.rf_result_overlay_vars.items():
            variable.set(layer in layers)

    def _on_rf_result_overlays_changed(self) -> None:
        layers = tuple(layer for layer, variable in self.rf_result_overlay_vars.items() if variable.get())
        enabled = self.rf_result_overlay_enabled_var.get()
        stimulus = self._sync_overlay_stimulus
        self.settings = replace(self.settings.with_overlay_layers(stimulus, layers), rf_result_overlay_enabled=enabled)
        self._on_control_changed()
        defaults = replace(
            self._app_root._rfm_settings.with_overlay_layers(stimulus, layers),
            rf_result_overlay_enabled=enabled,
        )
        try:
            save_viewer_settings(defaults, self._app_root._rfm_settings_path)
        except OSError as exc:
            messagebox.showerror("Could not save settings", str(exc), parent=self)
            return
        self._app_root._rfm_settings = defaults
        if stimulus is not None:
            for viewer in self._ready_viewers():
                if viewer._sync_overlay_stimulus is None:
                    viewer.settings = viewer.settings.with_overlay_layers(stimulus, layers)
        settings_window = self._app_root._rfm_settings_window
        if settings_window is not None and settings_window.winfo_exists():
            settings_window.rf_result_overlay_enabled_var.set(enabled)
            checks = (settings_window.rf_result_overlay_vars if stimulus is None
                      else settings_window.sync_overlay_vars[stimulus])
            for layer, variable in checks.items():
                variable.set(layer in layers)

    def _toggle_rf_result_overlay(self, layer: str | None) -> None:
        if layer is None:
            self.rf_result_overlay_enabled_var.set(not self.rf_result_overlay_enabled_var.get())
        else:
            variable = self.rf_result_overlay_vars[layer]
            variable.set(not variable.get())
        self._on_rf_result_overlays_changed()

    def _cycle_palette(self) -> None:
        try:
            index = PALETTES.index(self.palette_var.get())
        except ValueError:
            index = 0
        self.palette_var.set(PALETTES[(index + 1) % len(PALETTES)])

    def _show_shortcuts(self) -> None:
        primary = "Command" if sys.platform == "darwin" else "Ctrl"
        close_all = "Command+Option+W" if sys.platform == "darwin" else "Ctrl+Shift+W"
        messagebox.showinfo(
            "Keyboard Shortcuts",
            "← / →   Previous / next unit\n"
            "↑ / ↓   Previous / next timeline bin\n"
            "Shift+, / Shift+.   Coarser / finer by one source bin\n"
            "1–4   Switch visible plot tab\n"
            "Shift+1 / Shift+2   Toggle excitatory 1D / 2D overlay\n"
            "Shift+0   Show / hide RF overlays (keep selected layers)\n"
            "F   Invert Y\n"
            "P   Toggle Rectangle / Polar layout\n"
            "Shift+P   Cycle palette\n"
            "−   Toggle RF sum / A − B\n"
            "D   Show / hide Display Options\n"
            f"{primary}+Shift+.   Hide / show units filtered by RF bins\n"
            "Esc   Show Full Timeline Range\n"
            "[ / ]   Previous / next unit (legacy)\n"
            f"{primary}+O   Open an RF map\n"
            f"{primary}+T   Open an RF map in a new tab\n"
            f"{primary}+1–8 / 9   Select a document tab / last tab\n"
            "Ctrl+Tab / Ctrl+Shift+Tab   Next / previous document tab\n"
            f"{primary}+R   Reload current document and companions\n"
            f"{primary}+E   Open figure exporter\n"
            f"{primary}+Shift+E   Export displayed data CSV\n"
            f"{primary}+W   Close current document\n"
            f"{close_all}   Close all windows",
            parent=self,
        )

    def _show_about(self) -> None:
        if self.tk.call("tk", "windowingsystem") == "aqua":
            self.tk.call("::tk::mac::standardAboutPanel")
            return
        messagebox.showinfo(
            "About RF Map Viewer", "RF Map Viewer",
            detail=f"Version {APP_DISPLAY_VERSION} · {APP_EDITION} edition", parent=self.workspace,
        )

    def _open_support_documentation(self) -> None:
        path = support_documentation_path()
        if path is None:
            messagebox.showerror(
                "Support Documentation",
                "The local README.md could not be found in this installation.",
                parent=self,
            )
            return
        try:
            opened = webbrowser.open(path.as_uri())
        except (OSError, webbrowser.Error) as exc:
            messagebox.showerror(
                "Support Documentation",
                f"Could not open {path.name}:\n\n{exc}",
                parent=self,
            )
            return
        if not opened:
            messagebox.showerror(
                "Support Documentation",
                f"Could not open the local documentation:\n\n{path}",
                parent=self,
            )

    def _install_application_handlers(self) -> None:
        primary = "Command" if sys.platform == "darwin" else "Control"
        for keysym in ("w", "W"):
            self.bind(f"<{primary}-{keysym}>", self._close_window)
        self._app_root._rfm_application.bind_close_all(self.bind)
        self._app_root._rfm_active_viewer = self

    def _active_viewer(self) -> RFMViewer:
        return self._app_root._rfm_application.viewer()

    def _ready_viewers(self) -> list[RFMViewer]:
        windows = self._app_root._rfm_viewer_windows
        return [
            window
            for window in windows
            if window._viewer_ready
        ]

    @staticmethod
    def _next_union_unit_id(unit_ids: list[int], requested: int) -> int:
        if not unit_ids:
            raise ValueError("Cannot select a unit from an empty unit union")
        requested = int(requested)
        if requested in unit_ids:
            return requested
        return next((unit_id for unit_id in unit_ids if unit_id > requested), unit_ids[0])

    def _local_unit_index(self, unit_id: int) -> int | None:
        try:
            return self.data.unit_pool.index(int(unit_id))
        except ValueError:
            return None

    def _selected_unit_id_value(self) -> int:
        return int(self._selected_unit_id)

    def _selected_local_unit_index(self) -> int | None:
        navigation_ids = self._unit_navigation_ids()
        if not navigation_ids:
            if int(self.unit_idx.get()) != -1:
                self.unit_idx.set(-1)
            return None
        unit_id = self._selected_unit_id_value()
        if unit_id not in navigation_ids or not self._local_unit_is_visible(
            unit_id
        ):
            if int(self.unit_idx.get()) != -1:
                self.unit_idx.set(-1)
            return None
        local_index = self._local_unit_index(unit_id)
        if local_index is None:
            return None
        if int(self.unit_idx.get()) != local_index:
            self.unit_idx.set(local_index)
        archive = self.data.unit_archive
        if archive is not None and not archive.is_cached(local_index):
            archive.request(local_index)
            self._unit_cache_waiting = True
            if not self.data.unit_is_available(local_index):
                return None
        return local_index

    def _set_selected_unit_id(self, unit_id: int) -> None:
        unit_id = int(unit_id)
        self._selected_unit_id = unit_id
        local_index = self._local_unit_index(unit_id)
        if local_index is None:
            self.unit_idx.set(-1)
        else:
            self.unit_idx.set(local_index)
            self._last_supported_unit_id = unit_id
        if hasattr(self, "unit_combo"):
            self._sync_unit_combo()

    def _unit_filter_status(self, unit_id: int | None = None) -> str | None:
        if self.only_adn_var.get():
            if not self.adn_unit_ids:
                return f"No {self.roi_name} units saved for this probe. Use the Annotate ROI add-on to select units."
            if unit_id is not None and unit_id not in self.adn_unit_ids:
                return f"Cluster {unit_id} is outside ROI {self.roi_name}."
        if not self.settings.rf_filter_units_with_zero_bins:
            return None
        visible = self._local_quality_visible_unit_ids()
        if not visible:
            return (
                "No units pass the zero-spike RF-bin filter for the current "
                "RF window. Change the window or filter in Settings."
            )
        if unit_id is not None and self._local_unit_index(unit_id) is not None:
            if not self._local_unit_is_visible(unit_id):
                return (
                    f"Cluster {unit_id} is hidden by the zero-spike RF-bin "
                    "filter for the current RF window."
                )
        return None

    def _restore_local_unit_selection(self) -> None:
        local_units = RFMViewer._local_visible_unit_ids(self)
        if not local_units:
            self.unit_idx.set(-1)
            if hasattr(self, "unit_combo"):
                self._sync_unit_combo()
            return
        selected = self._selected_unit_id_value()
        if selected in local_units:
            target = selected
        else:
            last_supported = self._last_supported_unit_id
            target = int(last_supported) if last_supported in local_units else local_units[0]
        changed = target != selected or self._selected_local_unit_index() is None
        self._set_selected_unit_id(target)
        if changed and self._viewer_ready:
            self.selected_cell = None
            self._update_all()

    def _local_quality_visible_unit_ids(self) -> list[int]:
        unit_ids = [int(unit_id) for unit_id in self.data.unit_pool]
        settings = self.settings
        if not settings.rf_filter_units_with_zero_bins:
            return unit_ids
        start, end = self._source_bins_for_time_controls()
        threshold = settings.rf_zero_bin_threshold
        return [
            unit_id
            for index, unit_id in enumerate(unit_ids)
            if (
                self.data.unit_archive is not None
                and not self.data.unit_archive.is_cached(index)
            ) or self.data.zero_spike_spatial_bin_count(index, start, end) < threshold
        ]

    def _local_visible_unit_ids(self) -> list[int]:
        unit_ids = RFMViewer._local_quality_visible_unit_ids(self)
        if self.only_adn_var.get():
            return [unit_id for unit_id in unit_ids if unit_id in self.adn_unit_ids]
        return unit_ids

    def _exportable_unit_ids(self) -> list[int]:
        units = self._local_visible_unit_ids()
        if self.spatial_region is None or self.probe_geometry is None:
            return units
        in_region = set(self.probe_geometry.unit_ids_in_region(self.spatial_region, units))
        return [unit_id for unit_id in units if unit_id in in_region]

    def _local_unit_is_visible(self, unit_id: int) -> bool:
        if self.only_adn_var.get() and unit_id not in self.adn_unit_ids:
            return False
        return self._local_unit_passes_quality_filter(unit_id)

    def _local_unit_passes_quality_filter(self, unit_id: int) -> bool:
        if not self.settings.rf_filter_units_with_zero_bins:
            return True
        local_index = self._local_unit_index(unit_id)
        if local_index is None:
            return False
        archive = self.data.unit_archive
        if archive is not None and not archive.is_cached(local_index):
            return True
        start, end = self._source_bins_for_time_controls()
        return (
            self.data.zero_spike_spatial_bin_count(local_index, start, end)
            < self.settings.rf_zero_bin_threshold
        )

    def _workspace_unit_ids(self) -> list[int] | None:
        if not self._viewer_ready:
            return None
        return self._app_root._rfm_application.addon_runtime.navigation_units(self.workspace_document)

    def _unit_navigation_ids(self) -> list[int]:
        return self._filter_navigation_ids(self._workspace_unit_ids())

    def _filter_navigation_ids(self, unit_ids: list[int] | None) -> list[int]:
        if unit_ids is None:
            unit_ids = RFMViewer._local_visible_unit_ids(self)
        elif self.only_adn_var.get():
            unit_ids = [unit_id for unit_id in unit_ids if unit_id in self.adn_unit_ids]
        region = self.spatial_region
        geometry = self.probe_geometry
        if region is not None and geometry is not None:
            return geometry.unit_ids_in_region(region, unit_ids)
        return unit_ids

    def _reconcile_unit_filter_selection(self) -> None:
        """Keep selection valid as the RF sum window or filter settings change."""

        workspace_units = self._workspace_unit_ids()
        unit_ids = self._filter_navigation_ids(workspace_units)
        selected = self._selected_unit_id_value()
        if workspace_units is not None and self.only_adn_var.get() and selected not in self.adn_unit_ids:
            # Keep an externally selected cluster visible as unavailable in this ROI.
            self.unit_idx.set(-1)
            self._sync_unit_combo(unit_ids)
            return
        if not unit_ids:
            self.unit_idx.set(-1)
            if hasattr(self, "unit_combo"):
                self._sync_unit_combo(unit_ids)
            return
        if selected not in unit_ids:
            self.selected_cell = None
            self._set_selected_unit_id(self._next_union_unit_id(unit_ids, selected))
            return
        local_index = self._local_unit_index(selected)
        if local_index is None or not self._local_unit_is_visible(selected):
            self.unit_idx.set(-1)
        elif int(self.unit_idx.get()) != local_index:
            self.unit_idx.set(local_index)
        if hasattr(self, "unit_combo"):
            self._sync_unit_combo(unit_ids)

    def _workspace_documents_changed(self, event: str) -> None:
        application = self._app_root._rfm_application
        application.addon_runtime.event(event, self.workspace_document)
        application.refresh_workspace_controls()

    def _refresh_workspace_controls(self) -> None:
        runtime = self._app_root._rfm_application.addon_runtime
        actions = runtime.toolbar_actions(self.workspace_document)
        buttons = self.addon_toolbar_buttons
        keys = {key for key, _, _, _ in actions}
        for key in buttons.keys() - keys:
            buttons.pop(key).destroy()
        statuses = []
        if runtime.basic_sync_available:
            text, enabled, status = runtime.basic_sync.toolbar_action(self.workspace_document)
            self.basic_sync_button.configure(text=text)
            self.basic_sync_button.state(["!disabled"] if enabled else ["disabled"])
            self.basic_sync_button.grid(row=0, column=0, sticky="w", padx=(12, 0))
            if status:
                statuses.append(status)
        else:
            self.basic_sync_button.grid_remove()
        for column, (key, text, enabled, status) in enumerate(actions, start=1):
            if key not in buttons:
                buttons[key] = ttk.Button(
                    self.addon_toolbar, style=self.workspace_styles.toolbutton,
                    command=lambda key=key: self._open_workspace_command(key),
                )
            button = buttons[key]
            button.configure(text=text)
            button.state(["!disabled"] if enabled else ["disabled"])
            button.grid(row=0, column=column, sticky="w", padx=(12, 0))
            if status:
                statuses.append(status)
        self.addon_status_label.configure(text="\n".join(statuses))
        if statuses:
            self.addon_status_label.grid()
        else:
            self.addon_status_label.grid_remove()

    def _toggle_basic_sync(self) -> None:
        application = self._app_root._rfm_application
        if application.addon_runtime.basic_sync_available:
            application.addon_runtime.basic_sync.toggle(self.workspace_document)
            application.refresh_workspace_controls()

    def _open_workspace_command(self, key: str):
        self.workspace.select(self, focus=False)
        return self._app_root._rfm_application.open_addon(key, workspace_action=True)

    def _set_workspace_unit(self, unit_id: int, *, unavailable: bool = False) -> None:
        if self.spatial_region is not None and unit_id not in self._unit_navigation_ids():
            self.spatial_region = None
        if unit_id != self._selected_unit_id_value():
            self.selected_cell = None
        self._set_selected_unit_id(unit_id)
        if unavailable:
            self.unit_idx.set(-1)
        self._update_all()

    def _capture_pairing_state(self) -> ViewerSyncState:
        self._normalize_control_values()
        timeline_start_ms, timeline_end_ms = self._timeline_selected_time_bounds_ms()
        rf_start_ms, rf_end_ms = self._selected_time_bounds_ms()
        current_bin = max(0, min(self._time_group_count() - 1, self.bin_var.get()))
        anchor_center_ms = (
            self._time_group_center_ms(self._timeline_range_anchor)
            if self._timeline_range_anchor is not None
            else None
        )
        selected_y_midpoint: float | None = None
        selected_x_midpoint: float | None = None
        if self.selected_cell is not None:
            y_start, y_end, x_start, x_end = self.selected_cell
            selected_y_midpoint = (float(y_start) + float(y_end)) / 2.0
            selected_x_midpoint = (float(x_start) + float(x_end)) / 2.0

        value_mode = self.value_mode_var.get()
        if value_mode not in VALUE_MODES or not self.data.supports_value_mode(value_mode):
            value_mode = VALUE_MODE_COUNT
        palette = self.palette_var.get()
        if palette not in PALETTES:
            palette = PALETTES[0]
        polar_radius = self.polar_radius_var.get()
        if polar_radius not in POLAR_RADIUS_MODES:
            polar_radius = POLAR_RADIUS_MODES[1]
        selected_tab = self._active_tab_key()
        if selected_tab not in VIEWER_TABS:
            selected_tab = "rf"

        return ViewerSyncState(
            sync_fields=frozenset(self.settings.sync_fields),
            rf_overlay_enabled=self.settings.rf_result_overlay_enabled,
            rf_overlay_layers=self.settings.rf_result_overlay_layers,
            rf_overlay_style=self.settings.rf_result_overlay_style,
            sync_overlay_layers=self.settings.sync_overlay_layers,
            unit_id=self._selected_unit_id_value(),
            value_mode=value_mode,
            timeline_bin_center_ms=self._time_group_center_ms(current_bin),
            timeline_selection_start_ms=timeline_start_ms,
            timeline_selection_end_ms=timeline_end_ms,
            timeline_anchor_center_ms=anchor_center_ms,
            rf_start_ms=rf_start_ms,
            rf_end_ms=rf_end_ms,
            rf_subtract=bool(self.rf_subtract_var.get()),
            rf_subtract_start_ms=float(self.subtract_start_ms_var.get()),
            rf_subtract_end_ms=float(self.subtract_end_ms_var.get()),
            time_resolution_ms=float(self.time_res_ms_var.get()),
            x_bins=self._x_target_bins(),
            y_bins=self._y_target_bins(),
            smooth_radius=self._smooth_radius(),
            flip_y=bool(self.flip_y_var.get()),
            palette=palette,
            polar_radius=polar_radius,
            polar_layout=bool(self.polar_layout_var.get()),
            rgb_mode=bool(self.rgb_mode_var.get()),
            selected_cell_y_midpoint=selected_y_midpoint,
            selected_cell_x_midpoint=selected_x_midpoint,
            timeline_scroll_fraction=round(
                max(0.0, min(1.0, float(self._timeline_scroll_fraction))), 9
            ),
            selected_tab=selected_tab,
            tuning_plot_mode=self.tuning_plot_mode_var.get(),
            tuning_display_bins=normalize_hd_bin_count(
                self.tuning_display_bins_var.get()
            ),
            tuning_smoothing=bool(self.tuning_smoothing_var.get()),
            tuning_smooth_sigma=float(self.tuning_smooth_sigma_var.get()),
            tuning_compare_scale=bool(self.tuning_compare_scale_var.get()),
            show_tuning_curve=bool(self.show_tuning_curve_var.get()),
            show_waveform=bool(self.show_waveform_var.get()),
            show_probe_layout=bool(self.show_probe_layout_var.get()),
        )

    def _time_group_index_for_ms(self, time_ms: float) -> int:
        groups = self._time_groups()
        bounds = [self._time_group_bounds_ms(index) for index in range(len(groups))]
        for index, (start_ms, end_ms) in enumerate(bounds):
            if start_ms <= time_ms < end_ms or (
                index == len(bounds) - 1 and time_ms == end_ms
            ):
                return index
        return min(
            range(len(bounds)),
            key=lambda index: abs((bounds[index][0] + bounds[index][1]) / 2.0 - time_ms),
        )

    def _time_group_range_for_ms(self, start_ms: float, end_ms: float) -> AxisGroup:
        if start_ms > end_ms:
            start_ms, end_ms = end_ms, start_ms
        groups = self._time_groups()
        bounds = [self._time_group_bounds_ms(index) for index in range(len(groups))]
        if math.isclose(start_ms, end_ms):
            index = self._time_group_index_for_ms(start_ms)
            return index, index
        overlapping = [
            index
            for index, (group_start, group_end) in enumerate(bounds)
            if group_end > start_ms and group_start < end_ms
        ]
        if overlapping:
            return overlapping[0], overlapping[-1]
        return (
            self._time_group_index_for_ms(start_ms),
            self._time_group_index_for_ms(end_ms),
        )

    @staticmethod
    def _axis_group_for_midpoint(groups: list[AxisGroup], midpoint: float) -> AxisGroup:
        if not groups:
            return 0, 0
        axis_start = min(group[0] for group in groups)
        axis_end = max(group[1] for group in groups)
        midpoint = max(float(axis_start), min(float(axis_end), float(midpoint)))
        source_index = max(axis_start, min(axis_end, int(math.floor(midpoint + 0.5))))
        return next(
            (group for group in groups if group[0] <= source_index <= group[1]),
            min(groups, key=lambda group: abs((group[0] + group[1]) / 2.0 - midpoint)),
        )

    def _cell_for_pairing_midpoint(
        self,
        y_midpoint: float | None,
        x_midpoint: float | None,
    ) -> CellRef | None:
        if y_midpoint is None or x_midpoint is None:
            return None
        y_start, y_end = self._axis_group_for_midpoint(
            self._display_y_groups(), y_midpoint
        )
        x_start, x_end = self._axis_group_for_midpoint(self._x_groups(), x_midpoint)
        return y_start, y_end, x_start, x_end

    def _select_tab_key(self, key: str) -> None:
        if not hasattr(self, "notebook"):
            return
        for tab in self.notebook.tabs():
            if self._tab_keys.get(str(tab)) == key and self.notebook.tab(tab, "state") != "hidden":
                self.notebook.select(tab)
                return

    def _sync_tab_visibility(self) -> None:
        selected = self._active_tab_key()
        visible = self.settings.visible_tabs
        # Show replacements before hiding the active tab so Notebook always
        # has a selectable page, including when all old pages are hidden.
        for tab, key in self._tab_keys.items():
            if key in visible:
                self.notebook.tab(tab, state="normal")
        for tab, key in self._tab_keys.items():
            if key not in visible:
                self.notebook.hide(tab)
        self._select_tab_key(selected if selected in visible else visible[0])
        for index, key in enumerate(VIEWER_TABS):
            self._view_menu.entryconfigure(
                index, state="normal" if key in visible else "disabled",
                accelerator=str(visible.index(key) + 1) if key in visible else "",
            )

    def _apply_pairing_state(
        self,
        state: ViewerSyncState,
        fields: frozenset[str] = PAIR_SYNC_ALL_FIELDS,
    ) -> None:
        if not self._viewer_ready:
            return
        self._pair_apply_in_progress = True
        try:
            preserved_active_time_ms: float | None = None
            preserved_timeline_bounds_ms: tuple[float, float] | None = None
            preserved_anchor_time_ms: float | None = None
            if "time_resolution" in fields:
                if "active_time" not in fields:
                    preserved_active_time_ms = self._time_group_center_ms(self.bin_var.get())
                if "timeline_selection" not in fields:
                    preserved_timeline_bounds_ms = self._timeline_selected_time_bounds_ms()
                    if self._timeline_range_anchor is not None:
                        preserved_anchor_time_ms = self._time_group_center_ms(
                            self._timeline_range_anchor
                        )
            preserved_cell_midpoint: tuple[float, float] | None = None
            if (
                fields.intersection({"x_bins", "y_bins"})
                and "selected_cell" not in fields
                and self.selected_cell is not None
            ):
                y_start, y_end, x_start, x_end = self.selected_cell
                preserved_cell_midpoint = (
                    (float(y_start) + float(y_end)) / 2.0,
                    (float(x_start) + float(x_end)) / 2.0,
                )
            if "unit" in fields:
                if (
                    self.spatial_region is not None
                    and int(state.unit_id) not in self._unit_navigation_ids()
                ):
                    self.spatial_region = None
                self._set_selected_unit_id(state.unit_id)
            if "value_mode" in fields:
                value_mode = state.value_mode
                if (
                    value_mode not in VALUE_MODES
                    or not self.data.supports_value_mode(value_mode)
                ):
                    value_mode = VALUE_MODE_COUNT
                self.value_mode_var.set(value_mode)
            if "time_resolution" in fields:
                self.time_res_ms_var.set(format_ms(state.time_resolution_ms))
            if "x_bins" in fields:
                self.x_bins_var.set(max(1, min(self.data.n_x, int(state.x_bins))))
            if "y_bins" in fields:
                self.y_bins_var.set(max(1, min(self.data.n_y, int(state.y_bins))))
            if "smoothing" in fields:
                self.smooth_radius_var.set(max(0, min(3, int(state.smooth_radius))))
            if "rf_overlay" in fields:
                self.settings = replace(self.settings, rf_result_overlay_enabled=state.rf_overlay_enabled)
                self.rf_result_overlay_enabled_var.set(state.rf_overlay_enabled)
            if "rf_overlay_layers" in fields:
                self.settings = replace(self.settings, rf_result_overlay_layers=state.rf_overlay_layers,
                                        sync_overlay_layers=state.sync_overlay_layers,
                                        rf_result_overlay_style=state.rf_overlay_style)
                self._sync_rf_overlay_checks()
            if "flip_y" in fields:
                self.flip_y_var.set(bool(state.flip_y))
            if "palette" in fields:
                self.palette_var.set(
                    state.palette if state.palette in PALETTES else PALETTES[0]
                )
            if "polar_radius" in fields:
                self.polar_radius_var.set(
                    state.polar_radius
                    if state.polar_radius in POLAR_RADIUS_MODES
                    else POLAR_RADIUS_MODES[1]
                )
            if "spatial_format" in fields:
                self.polar_layout_var.set(bool(state.polar_layout))
            if "delay_rgb" in fields:
                self.rgb_mode_var.set(bool(state.rgb_mode))
            if "rf_range" in fields:
                self._rf_mode_ranges[self._rf_controls_subtract] = self._selected_time_bounds_ms()
                self._rf_controls_subtract = state.rf_subtract
                self.range_start_ms_var.set(format_ms(state.rf_start_ms))
                self.range_end_ms_var.set(format_ms(state.rf_end_ms))
                self.rf_subtract_var.set(state.rf_subtract)
                self.subtract_start_ms_var.set(format_ms(state.rf_subtract_start_ms))
                self.subtract_end_ms_var.set(format_ms(state.rf_subtract_end_ms))
            if "timeline_scroll" in fields:
                self._timeline_scroll_fraction = max(
                    0.0, min(1.0, float(state.timeline_scroll_fraction))
                )
            if "tuning_display" in fields:
                self.tuning_plot_mode_var.set(
                    state.tuning_plot_mode
                    if state.tuning_plot_mode in TUNING_PLOT_MODES
                    else "Auto"
                )
                self.tuning_display_bins_var.set(
                    normalize_hd_bin_count(state.tuning_display_bins)
                )
                self.tuning_smoothing_var.set(bool(state.tuning_smoothing))
                self.tuning_smooth_sigma_var.set(
                    state.tuning_smooth_sigma
                    if math.isfinite(state.tuning_smooth_sigma)
                    and state.tuning_smooth_sigma > 0.0
                    else DEFAULT_HD_SMOOTH_SIGMA
                )
                self.tuning_compare_scale_var.set(bool(state.tuning_compare_scale))
                self._tuning_processed_cache = None
                self._tuning_scale_cache = None
            if "optional_views" in fields:
                self.show_tuning_curve_var.set(bool(state.show_tuning_curve))
                self.show_waveform_var.set(bool(state.show_waveform))
                self.show_probe_layout_var.set(bool(state.show_probe_layout))
                self._sync_optional_view_visibility(redraw=False)
                if (
                    state.show_probe_layout
                    and self.probe_geometry is None
                    and self.settings.auto_load_probe_layout
                ):
                    self.probe_geometry = discover_probe_geometry(self.data.path)
                    self._probe_static_signature = None
                if (
                    state.show_tuning_curve
                    and self.tuning_curve_data is None
                    and self.settings.auto_load_tuning_curve
                ):
                    candidate = discover_tuning_curve_path(
                        self.data.path,
                        self.settings.tuning_curve_session,
                    )
                    if candidate is not None:
                        self._load_tuning_curve_path(
                            candidate, show_error=False, redraw=False
                        )

            self._normalize_control_values()
            if "active_time" in fields:
                self.bin_var.set(
                    self._time_group_index_for_ms(state.timeline_bin_center_ms)
                )
            elif preserved_active_time_ms is not None:
                self.bin_var.set(self._time_group_index_for_ms(preserved_active_time_ms))
            if "timeline_selection" in fields:
                timeline_start, timeline_end = self._time_group_range_for_ms(
                    state.timeline_selection_start_ms,
                    state.timeline_selection_end_ms,
                )
                self.range_start_var.set(timeline_start)
                self.range_end_var.set(timeline_end)
                self._timeline_range_anchor = (
                    self._time_group_index_for_ms(state.timeline_anchor_center_ms)
                    if state.timeline_anchor_center_ms is not None
                    else None
                )
            elif preserved_timeline_bounds_ms is not None:
                timeline_start, timeline_end = self._time_group_range_for_ms(
                    *preserved_timeline_bounds_ms
                )
                self.range_start_var.set(timeline_start)
                self.range_end_var.set(timeline_end)
                self._timeline_range_anchor = (
                    self._time_group_index_for_ms(preserved_anchor_time_ms)
                    if preserved_anchor_time_ms is not None
                    else None
                )
            if "selected_cell" in fields:
                self.selected_cell = self._cell_for_pairing_midpoint(
                    state.selected_cell_y_midpoint,
                    state.selected_cell_x_midpoint,
                )
            elif preserved_cell_midpoint is not None:
                self.selected_cell = self._cell_for_pairing_midpoint(
                    *preserved_cell_midpoint
                )
            if "selected_tab" in fields:
                self._select_tab_key(state.selected_tab)
            if fields.intersection(
                {
                    "unit",
                    "value_mode",
                    "time_resolution",
                    "x_bins",
                    "y_bins",
                    "smoothing",
                    "flip_y",
                    "palette",
                    "polar_radius",
                    "spatial_format",
                    "delay_rgb",
                    "rf_range",
                    "tuning_display",
                    "optional_views",
                }
            ):
                self._timeline_preview_cache_key = None
                self._timeline_preview_images = {}
            self._update_all()
            if "timeline_scroll" in fields:
                self._restore_timeline_scroll()
        finally:
            self._pair_apply_in_progress = False

    def _apply_pairing_scroll_fraction(self, fraction: float) -> None:
        if not self._viewer_ready:
            return
        self._pair_apply_in_progress = True
        try:
            fraction = max(0.0, min(1.0, float(fraction)))
            self._timeline_scroll_fraction = fraction
            canvas = self.canvases.get("timeline") if hasattr(self, "canvases") else None
            if canvas is not None:
                try:
                    first, last = canvas.yview()
                except (tk.TclError, TypeError, ValueError):
                    offset = None
                else:
                    offset = timeline_scroll_offset(fraction, first, last)
                if offset is not None:
                    self._restoring_timeline_scroll = True
                    try:
                        canvas.yview_moveto(offset)
                    finally:
                        self._restoring_timeline_scroll = False
        finally:
            self._pair_apply_in_progress = False

    def _publish_pairing_state_if_changed(self) -> None:
        if self._viewer_ready and not self._pair_apply_in_progress:
            self._app_root._rfm_application.addon_runtime.event("changed", self.workspace_document)

    def _show_settings(self) -> None:
        active = self._active_viewer()
        if not active._viewer_ready and active._startup_chooser_frame is None:
            active._show_settings_when_ready = True
            return
        existing = self._app_root._rfm_settings_window
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.owner = active
                    existing.transient(active.workspace)
                    existing._preview_result_paths()
                    existing.deiconify()
                    existing.lift()
                    existing.focus_force()
                    return
            except tk.TclError:
                pass
        window = SettingsWindow(active, self._app_root._rfm_application.updates)
        self._app_root._rfm_settings_window = window
        window.lift()
        window.focus_force()

    def _apply_viewer_settings(
        self,
        settings: ViewerSettings,
        *,
        persist: bool,
        broadcast: bool,
        fields: frozenset[str] = PAIR_SYNC_ALL_FIELDS,
    ) -> bool:
        previous = self.settings
        if persist:
            try:
                save_viewer_settings(settings, self._app_root._rfm_settings_path)
            except OSError as exc:
                messagebox.showerror("Could not save settings", str(exc), parent=self)
                return False
            defaults = self._app_root._rfm_settings
            opening_mode_changed = defaults.open_files_in_tabs != settings.open_files_in_tabs
            profiles_changed = defaults.sync_overlay_layers != settings.sync_overlay_layers
            border_style_changed = defaults.rf_result_overlay_style != settings.rf_result_overlay_style
            self._app_root._rfm_settings = settings
            if opening_mode_changed:
                for workspace in {doc.workspace for doc in self._app_root._rfm_viewer_windows}:
                    workspace.refresh()
            for window in self._app_root._rfm_viewer_windows:
                if window is not self:
                    redraw_border = window.settings.rf_result_overlay_style != settings.rf_result_overlay_style
                    window.settings = replace(
                        window.settings, visible_tabs=settings.visible_tabs,
                        open_files_in_tabs=settings.open_files_in_tabs,
                        default_viewer_tab=settings.default_viewer_tab,
                        rf_result_layout_pattern=settings.rf_result_layout_pattern,
                        rf_result_overlay_style=settings.rf_result_overlay_style,
                        sync_fields=settings.sync_fields,
                    )
                    if window._viewer_ready:
                        window.results_pane.set_layout_pattern(settings.rf_result_layout_pattern)
                        window._sync_tab_visibility()
                        if redraw_border:
                            window._schedule_redraw()
            if profiles_changed:
                for window in self._app_root._rfm_viewer_windows:
                    window.settings = replace(window.settings, sync_overlay_layers=settings.sync_overlay_layers)
                    if window._viewer_ready and window._sync_overlay_stimulus is not None:
                        window._sync_rf_overlay_checks()
                        window._schedule_redraw()
            if defaults.sync_fields != settings.sync_fields or profiles_changed:
                self.settings = replace(self.settings, sync_fields=settings.sync_fields)
                # Publish the active view first. Each other group seeds its own newly shared controls.
                ready = self._ready_viewers()
                ready.sort(key=lambda window: window is not self)
                unit_was_shared = "unit" in defaults.sync_fields
                share_unit = "unit" in settings.sync_fields
                for window in ready:
                    if unit_was_shared and not share_unit:
                        window._restore_local_unit_selection()
                    window._publish_pairing_state_if_changed()
                    if unit_was_shared != share_unit:
                        window._sync_unit_combo()
                self._app_root._rfm_application.refresh_workspace_controls()
                if replace(defaults, sync_fields=settings.sync_fields,
                           sync_overlay_layers=settings.sync_overlay_layers) == settings:
                    return True

        self.settings = settings
        if self._viewer_ready:
            self._apply_document_settings(previous, settings, fields)
            if broadcast:
                self._app_root._rfm_application.addon_runtime.event("settings", self.workspace_document, settings)
        if persist and border_style_changed:
            # Other sync groups keep a snapshot for documents that join later.
            for window in self._ready_viewers():
                if window is not self:
                    window._publish_pairing_state_if_changed()
        return True

    def _apply_document_settings(
        self, previous: ViewerSettings, settings: ViewerSettings, fields: frozenset[str],
    ) -> None:
        self.results_pane.set_layout_pattern(settings.rf_result_layout_pattern)
        if not settings.show_probe_unit_info:
            self.probe_canvas.delete("hover")

        old_show_probe = bool(self.show_probe_layout_var.get())
        old_show_tuning = bool(self.show_tuning_curve_var.get())
        old_show_waveform = bool(self.show_waveform_var.get())
        tuning_session_changed = (
            settings.tuning_curve_session != previous.tuning_curve_session
        )
        needs_optional_autoload = tuning_session_changed
        previous_pair_apply = self._pair_apply_in_progress
        self._pair_apply_in_progress = True
        try:
            value_mode = settings.rf_value_mode
            if not self.data.supports_value_mode(value_mode):
                value_mode = VALUE_MODE_COUNT
            for field, variable, value in (
                ("value_mode", self.value_mode_var, value_mode),
                ("time_resolution", self.time_res_ms_var, format_ms(settings.rf_time_resolution_ms)),
                ("x_bins", self.x_bins_var, min(self.data.n_x, settings.rf_x_bins or self.data.n_x)),
                ("y_bins", self.y_bins_var, min(self.data.n_y, settings.rf_y_bins or self.data.n_y)),
                ("smoothing", self.smooth_radius_var, settings.rf_smooth_radius),
                ("flip_y", self.flip_y_var, settings.rf_flip_y),
                ("palette", self.palette_var, settings.rf_palette),
                ("polar_radius", self.polar_radius_var, settings.rf_polar_radius),
                ("spatial_format", self.polar_layout_var, settings.rf_polar_layout),
                ("delay_rgb", self.rgb_mode_var, settings.rf_rgb_mode),
                ("rf_overlay", self.rf_result_overlay_enabled_var, settings.rf_result_overlay_enabled),
                ("tuning_display", self.tuning_plot_mode_var, settings.tuning_plot_mode),
                ("tuning_display", self.tuning_layout_var, settings.tuning_layout),
                ("tuning_display", self.tuning_display_bins_var, settings.tuning_display_bins),
                ("tuning_display", self.tuning_smoothing_var, settings.tuning_smoothing),
                ("tuning_display", self.tuning_smooth_sigma_var, settings.tuning_smooth_sigma),
                ("tuning_display", self.tuning_compare_scale_var, settings.tuning_compare_scale),
                ("optional_views", self.show_probe_layout_var, settings.show_probe_layout),
                ("optional_views", self.show_tuning_curve_var, settings.show_tuning_curve),
                ("optional_views", self.show_waveform_var, settings.show_waveform),
            ):
                if field in fields:
                    variable.set(value)
            if "rf_range" in fields:
                self._reset_rf_window_defaults()
            if "rf_overlay_layers" in fields:
                self._sync_rf_overlay_checks()
            if tuning_session_changed:
                with self.data._hd_tuning_lock:
                    self.data._hd_tuning = None
                    self.data._hd_tuning_identity = None
                    self.data._hd_tuning_error = None
                    # Prevent another consumer from falling back to a different
                    # session while the exact configured session is reloaded.
                    self.data._hd_tuning_checked = True
                self.tuning_curve_data = None
                self._tuning_curve_error = None
                self._tuning_curve_candidate = None
                self._tuning_auto_visibility = True
            mode_changed = "optional_views" in fields and (
                self.waveform_channel_mode_var.get()
                != settings.waveform_channel_mode
            )
            if mode_changed:
                self.waveform_channel_mode_var.set(settings.waveform_channel_mode)
            if mode_changed or (
                old_show_waveform and not self.show_waveform_var.get()
            ):
                self.waveform_payload = None
                self._waveform_payload_key = None
                self._waveform_error = None
                self._waveform_error_key = None
                self._waveform_loading_key = None
                self._waveform_generation += 1
            self._tuning_processed_cache = None
            self._tuning_scale_cache = None

            self._sync_optional_view_visibility(redraw=False)
            self._sync_tab_visibility()
            if self.show_probe_layout_var.get() and self.probe_geometry is None:
                should_load_probe = settings.auto_load_probe_layout and (
                    not old_show_probe or not previous.auto_load_probe_layout
                )
                if should_load_probe:
                    needs_optional_autoload = True
            if self.show_tuning_curve_var.get() and self.tuning_curve_data is None:
                should_load_tuning = settings.auto_load_tuning_curve and (
                    tuning_session_changed
                    or not old_show_tuning
                    or not previous.auto_load_tuning_curve
                )
                if should_load_tuning:
                    needs_optional_autoload = True
            self._normalize_control_values()
            self._timeline_preview_cache_key = None
            self._timeline_preview_images = {}
            self._sync_unit_combo()
            self._update_all()
        finally:
            self._pair_apply_in_progress = previous_pair_apply

        if needs_optional_autoload:
            self._schedule_optional_autoload()

    def _dispatch_macos_open_application(self) -> None:
        self._app_root._rfm_application.reopen()

    def _confirm_adn_close(self) -> bool:
        window = getattr(self, "_adn_window", None)
        return window is None or not window.winfo_exists() or window.confirm_close()

    def _can_close_document(self) -> bool:
        if _active_export_jobs(self._app_root, self):
            messagebox.showinfo(
                "Export is running",
                "Wait for this window's export to finish before closing it.",
                parent=self,
            )
            return False
        return self._confirm_adn_close()

    def _close_window(self, _event: object | None = None) -> None:
        if self._can_close_document():
            self.destroy()

    def _quit_application(self, _event: object | None = None) -> None:
        self._app_root._rfm_application.quit()

    def _open_json_window(self, path: Path, *, in_tab: bool = False) -> RFMViewer | None:
        path = Path(path).expanduser()
        try:
            use_background_load = (
                path.stat().st_size >= ASYNC_DOCUMENT_LOAD_BYTES or is_indexed_rfmap(path)
            )
        except OSError:
            use_background_load = False
        workspace = self.workspace if in_tab or self._app_root._rfm_settings.open_files_in_tabs else None
        if use_background_load:
            window = RFMViewer(startup_path=path, master=self._app_root, workspace=workspace)
            window._cancel_startup_callback()
            window._startup_after = window.after_idle(
                lambda: window._load_startup_document(path)
            )
            window.lift()
            return window
        try:
            data = RFMappingData(path)
        except Exception as exc:
            messagebox.showerror("Could not open RF map", str(exc), parent=self)
            return None
        window = RFMViewer(data, master=self._app_root, workspace=workspace)
        window.lift()
        return window

    def _open_json(self, _event: object | None = None, *, in_tab: bool = False) -> None:
        initial_dir = (
            self.data.path.parent
            if self._viewer_ready
            else startup_file_dialog_directory()
        )
        path = filedialog.askopenfilename(
            parent=self,
            title="Open RF mapping file",
            initialdir=str(initial_dir),
            filetypes=RF_DOCUMENT_FILETYPES,
        )
        if path:
            if in_tab and (self._viewer_ready or self.document_path is not None):
                self._open_json_window(Path(path), in_tab=True)
            else:
                self._open_document_path(Path(path))

    def _open_document_path(self, path: Path) -> None:
        if self._viewer_ready or self.document_path is not None:
            self._open_json_window(path)
        else:
            self.document_path = path
            self._cancel_startup_callback()
            self._remove_startup_chooser_shell()
            self._startup_after = self.after_idle(
                lambda: self._load_startup_document(path)
            )

    def _open_external_companion(self, path: Path) -> bool:
        """Attach a Finder-opened companion to this RF document window."""

        if not self._viewer_ready:
            self._pending_open_documents.append(path)
            return True
        kind = document_kind(path)
        if kind == "tuning":
            return self._load_tuning_curve_path(path)
        if kind == "probe":
            return self._load_probe_geometry_path(path)
        raise ValueError(f"Not a companion document: {path}")

    def _on_macos_open_documents(self, *paths: str) -> None:
        documents = [Path(raw_path).expanduser() for raw_path in paths]
        if not documents:
            return
        rf_documents = [path for path in documents if document_kind(path) == "rf"]
        companions = [
            path
            for path in documents
            if document_kind(path) in {"tuning", "probe"}
        ]
        if not self._viewer_ready and self.document_path is None:
            pending = getattr(self, "_pending_open_documents", None)
            if pending is None:
                pending = []
                self._pending_open_documents = pending
            pending.extend(companions)
            if not rf_documents:
                return
            self._cancel_startup_callback()
            selected, *additional = rf_documents
            self.document_path = selected

            def load_documents() -> None:
                self._load_startup_document(selected)
                for path in additional:
                    self._open_json_window(path)

            self._startup_after = self.after_idle(
                load_documents
            )
            return

        companion_target = self
        for index, path in enumerate(rf_documents):
            # Finder can repeat the launch argument while its page is still decoding.
            if not self._viewer_ready and self.document_path.resolve() == path.resolve():
                opened = self
            else:
                opened = self._open_json_window(path)
            if index == 0 and opened is not None:
                companion_target = opened
        for path in companions:
            companion_target._open_external_companion(path)

    def _json_choice_label(self, path: Path) -> str:
        try:
            rel = path.relative_to(Path.cwd())
        except ValueError:
            rel = path
        modified = safe_mtime(path)
        stamp = ""
        if modified > 0:
            try:
                from datetime import datetime

                stamp = datetime.fromtimestamp(modified).strftime("  %Y-%m-%d %H:%M")
            except (OSError, ValueError):
                stamp = ""
        return f"{rel}{stamp}"

    def _sync_json_menu(self) -> None:
        current = _resolve_existing_file(self.data.path) or self.data.path
        self.json_paths = discover_json_files(current_path=current)
        if current not in self.json_paths:
            self.json_paths.insert(0, current)
        labels = [self._json_choice_label(path) for path in self.json_paths]
        self._json_choice_to_path = dict(zip(labels, self.json_paths))
        menu = getattr(self, "_discovered_json_menu", None)
        if menu is None:
            return
        menu.delete(0, "end")
        if not labels:
            menu.add_command(label="No RF mapping files found", state="disabled")
            return
        for label, path in zip(labels, self.json_paths):
            menu.add_command(
                label=label,
                command=lambda selected=path: self._open_json_window(selected),
            )

    def _sync_json_combo(self) -> None:
        """Compatibility alias retained for the minimal 1.9 call surface."""

        self._sync_json_menu()

    def _on_json_selected(self, _event: object | None = None) -> None:
        combo = getattr(self, "json_combo", None)
        if combo is None:
            return
        choice = combo.get()
        path = self._json_choice_to_path.get(choice)
        if path is None:
            return
        if _resolve_existing_file(self.data.path) == path:
            return
        self._open_json_window(path)

    def _autoload_optional_resources(self, *, redraw: bool = True) -> None:
        if self.show_probe_layout_var.get() and self.settings.auto_load_probe_layout:
            self.probe_geometry = self.data.probe_geometry()
            self._probe_static_signature = None
            self._refresh_file_labels()
        if self.show_tuning_curve_var.get() and self.settings.auto_load_tuning_curve:
            candidate = discover_tuning_curve_path(
                self.data.path,
                self.settings.tuning_curve_session,
            )
            if candidate is not None:
                self._load_tuning_curve_path(
                    candidate, show_error=False, redraw=False
                )
        if redraw:
            self._draw_probe_canvas()
            if self._active_tab_key() in {"rf", "results"}:
                self._draw_tuning_curve()

    def _autoload_optional_resources_deferred(self, generation: int) -> None:
        self._optional_autoload_after = None
        if (
            generation != self._optional_autoload_generation
            or not self._viewer_ready
            or self._quitting
        ):
            return
        snapshot = {
            "generation": generation,
            "data": self.data,
            "data_path": self.data.path,
            "load_probe": bool(
                self.show_probe_layout_var.get()
                and self.settings.auto_load_probe_layout
            ),
            "load_tuning": bool(
                self.show_tuning_curve_var.get()
                and self.settings.auto_load_tuning_curve
            ),
            "tuning_session": int(self.settings.tuning_curve_session),
            "cluster_id": self._selected_unit_id_value(),
            "tuning_bins": normalize_hd_bin_count(
                self.tuning_display_bins_var.get()
            ),
            "tuning_smoothing": bool(self.tuning_smoothing_var.get()),
            "tuning_sigma": float(self.tuning_smooth_sigma_var.get()),
        }
        self._optional_loading_stage = (
            "companions" if snapshot["load_probe"] or snapshot["load_tuning"] else None
        )
        self._sync_loading_progress()
        threading.Thread(
            target=self._optional_autoload_worker,
            args=(snapshot,),
            name=f"rfmapping-optional-{generation}",
            daemon=True,
        ).start()
        self._schedule_optional_result_poll()

    def _optional_autoload_worker(self, snapshot: Mapping[str, object]) -> None:
        """Discover and parse optional files without blocking Tk's UI thread."""

        result: dict[str, object] = {
            "generation": snapshot.get("generation"),
            "data_path": snapshot.get("data_path"),
            "probe_geometry": None,
            "tuning_path": None,
            "tuning_identity": None,
            "tuning_data": None,
            "tuning_error": None,
            "worker_error": None,
            "processed": None,
            "processed_cluster": snapshot.get("cluster_id"),
            "processed_bins": snapshot.get("tuning_bins"),
            "processed_smoothing": snapshot.get("tuning_smoothing"),
            "processed_sigma": snapshot.get("tuning_sigma"),
        }
        try:
            data = snapshot.get("data", self.data)
            if not isinstance(data, RFMappingData):
                raise TypeError("Optional-load snapshot lost its RF data owner")
            data_path = data.path
            result["data_path"] = data_path
            if snapshot["load_probe"]:
                self._optional_result_queue.put({
                    "generation": snapshot["generation"], "data_path": data_path, "loading": "probe",
                })
                try:
                    found = discover_probe_geometry_paths(data_path)
                    if found is not None:
                        name, positions, channels = found
                        geometry, identities = data.read_probe_geometry(positions, channels, probe_name=name)
                        result.update(probe_geometry=geometry, probe_identities=identities)
                except Exception as exc:
                    result["probe_error"] = str(exc)
                    result["worker_error"] = f"{type(exc).__name__}: {exc}"
            if snapshot["load_tuning"]:
                self._optional_result_queue.put({
                    "generation": snapshot["generation"], "data_path": data_path, "loading": "tuning",
                })
                candidate = discover_tuning_curve_path(
                    data_path,
                    int(
                        snapshot.get(
                            "tuning_session",
                            DEFAULT_TUNING_CURVE_SESSION,
                        )
                    ),
                )
                result["tuning_path"] = candidate
                if candidate is not None:
                    identity = FrozenFileIdentity.capture(candidate)
                    tuning_data = TuningCurveData.load(identity.path)
                    identity.verify_path()
                    result["tuning_identity"] = identity
                    result["tuning_data"] = tuning_data
                    raw_rates = tuning_data.rates_for(int(snapshot["cluster_id"]))
                    if raw_rates is not None:
                        result["processed"] = tuning_data.processed_for(
                            int(snapshot["cluster_id"]),
                            int(snapshot["tuning_bins"]),
                            smoothing=bool(snapshot["tuning_smoothing"]),
                            sigma=float(snapshot["tuning_sigma"]),
                        )
        except Exception as exc:
            result["worker_error"] = f"{type(exc).__name__}: {exc}"
            if snapshot.get("load_tuning"):
                if isinstance(exc, (ImportError, OSError, ValueError, RuntimeError)):
                    result["tuning_error"] = str(exc)
                else:
                    result["tuning_error"] = "Could not auto-load tuning curves."
        finally:
            # Always end the matching poll generation, even if mounted-volume
            # discovery or optional preprocessing fails unexpectedly.
            self._optional_result_queue.put(result)

    def _schedule_optional_result_poll(self) -> None:
        if self._optional_poll_after is not None:
            return
        self._optional_poll_after = self.after(30, self._poll_optional_results)

    def _poll_optional_results(self) -> None:
        self._optional_poll_after = None
        current_result: dict[str, object] | None = None
        while True:
            try:
                candidate = self._optional_result_queue.get_nowait()
            except queue.Empty:
                break
            if (candidate.get("generation") != self._optional_autoload_generation
                    or candidate.get("data_path") != self.data.path):
                continue
            if "loading" in candidate:
                self._optional_loading_stage = candidate["loading"]
            else:
                self._optional_loading_stage = None
                current_result = candidate
        self._sync_loading_progress()
        if current_result is None:
            if not self._quitting:
                self._schedule_optional_result_poll()
            return
        if (
            current_result.get("data_path") != self.data.path
            or not self._viewer_ready
        ):
            return

        if (
            self.show_probe_layout_var.get()
            and self.settings.auto_load_probe_layout
            and self.probe_geometry is None
        ):
            geometry = current_result.get("probe_geometry")
            if isinstance(geometry, ProbeGeometry):
                try:
                    self.data._publish_probe_geometry(geometry, current_result["probe_identities"])
                except (OSError, ValueError, RuntimeError) as exc:
                    current_result["probe_error"] = str(exc)
                else:
                    self.probe_geometry = geometry
                    self._probe_static_signature = None
                    self._refresh_file_labels()
            if current_result.get("probe_error"):
                self.status_label.configure(text=f"Probe: {current_result['probe_error']}")

        if (
            self.show_tuning_curve_var.get()
            and self.settings.auto_load_tuning_curve
            and self.tuning_curve_data is None
        ):
            tuning_path = current_result.get("tuning_path")
            tuning_data = current_result.get("tuning_data")
            if isinstance(tuning_path, Path):
                self._tuning_curve_candidate = tuning_path
            if isinstance(tuning_data, TuningCurveData):
                identity = current_result.get("tuning_identity")
                if not isinstance(identity, FrozenFileIdentity):
                    tuning_data = None
                    current_result["tuning_error"] = (
                        "Could not verify the discovered tuning-curve file."
                    )
                else:
                    try:
                        self.data._publish_hd_tuning(identity, tuning_data)
                    except (OSError, ValueError, RuntimeError) as exc:
                        tuning_data = None
                        current_result["tuning_error"] = str(exc)
            if isinstance(tuning_data, TuningCurveData):
                self.tuning_curve_data = tuning_data
                self._tuning_curve_error = None
                self._tuning_scale_cache = None
                processed = current_result.get("processed")
                processed_cluster = int(current_result["processed_cluster"])
                if (
                    isinstance(processed, tuple)
                    and len(processed) == 2
                    and processed_cluster == self._selected_unit_id_value()
                    and int(current_result["processed_bins"])
                    == normalize_hd_bin_count(self.tuning_display_bins_var.get())
                    and bool(current_result["processed_smoothing"])
                    == bool(self.tuning_smoothing_var.get())
                    and math.isclose(
                        float(current_result["processed_sigma"]),
                        float(self.tuning_smooth_sigma_var.get()),
                    )
                ):
                    key = (
                        tuning_data.path,
                        processed_cluster,
                        int(current_result["processed_bins"]),
                        bool(current_result["processed_smoothing"]),
                        float(current_result["processed_sigma"]),
                    )
                    self._tuning_processed_cache = (key, processed[0], processed[1])
            elif current_result.get("tuning_error"):
                self._tuning_curve_error = str(current_result["tuning_error"])
        self._sync_tuning_collapsed_state(schedule_redraw=False)
        self._draw_probe_canvas()
        if self._active_tab_key() in {"rf", "results"}:
            self._draw_tuning_curve()

    def _schedule_optional_autoload(self) -> None:
        if self._optional_autoload_after is not None:
            try:
                self.after_cancel(self._optional_autoload_after)
            except tk.TclError:
                pass
        self._optional_autoload_generation += 1
        self._optional_loading_stage = None
        self._sync_loading_progress()
        generation = self._optional_autoload_generation
        # Give Tk a chance to map and paint the RF window before starting the
        # mounted-volume discovery worker.
        self._optional_autoload_after = self.after(
            100,
            lambda: self._autoload_optional_resources_deferred(generation),
        )

    def _load_tuning_curve_path(
        self,
        path: Path,
        *,
        show_error: bool = True,
        redraw: bool = True,
    ) -> bool:
        resolved = Path(path).expanduser().resolve()
        previous_data = self.tuning_curve_data
        previous_error = self._tuning_curve_error
        previous_candidate = self._tuning_curve_candidate
        try:
            data = self.data.attach_hd_tuning(resolved)
        except (OSError, ValueError, RuntimeError) as exc:
            if show_error:
                self.tuning_curve_data = previous_data
                self._tuning_curve_error = previous_error
                self._tuning_curve_candidate = previous_candidate
                messagebox.showerror("Could not attach tuning curves", str(exc), parent=self)
            else:
                self.tuning_curve_data = None
                self._tuning_curve_error = str(exc)
                self._tuning_curve_candidate = resolved
                self._tuning_processed_cache = None
                self._tuning_scale_cache = None
                self._sync_tuning_collapsed_state(schedule_redraw=False)
            if redraw:
                self._draw_tuning_curve()
            return False
        self.tuning_curve_data = data
        self._tuning_curve_error = None
        self._tuning_curve_candidate = resolved
        self._tuning_processed_cache = None
        self._tuning_scale_cache = None
        self._tuning_auto_visibility = True
        self._sync_tuning_collapsed_state(schedule_redraw=False)
        if redraw:
            self._draw_tuning_curve()
        return True

    def _attach_tuning_curve(self) -> None:
        if not self.show_tuning_curve_var.get():
            return
        initial_dir = (
            self._tuning_curve_candidate.parent
            if self._tuning_curve_candidate is not None
            else self.data.path.parent
        )
        path = filedialog.askopenfilename(
            parent=self,
            title="Attach tuning curves",
            initialdir=str(initial_dir),
            filetypes=TUNING_CURVE_FILETYPES,
        )
        if path:
            self._load_tuning_curve_path(Path(path))

    def _clear_tuning_curve(self) -> None:
        with self.data._hd_tuning_lock:
            self.data._hd_tuning = None
            self.data._hd_tuning_identity = None
            self.data._hd_tuning_error = None
            self.data._hd_tuning_checked = True
        self.tuning_curve_data = None
        self._tuning_curve_error = None
        self._tuning_curve_candidate = None
        self._tuning_processed_cache = None
        self._tuning_scale_cache = None
        self._tuning_auto_visibility = True
        self._sync_tuning_collapsed_state(schedule_redraw=False)
        self._draw_tuning_curve()

    def _on_tuning_curve_click(self, _event: object | None = None) -> None:
        if self.show_tuning_curve_var.get() and self.tuning_curve_data is None:
            self._attach_tuning_curve()

    def _load_probe_geometry_path(
        self,
        positions: Path,
        *,
        channels: Path | None = None,
        show_error: bool = True,
        redraw: bool = True,
    ) -> bool:
        previous_geometry = self.probe_geometry
        try:
            geometry = self.data.attach_probe_geometry(
                positions,
                channels or self._infer_attached_channels_path(positions),
                probe_name=probe_name_for_json(self.data.path) or positions.parent.name,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            self.probe_geometry = previous_geometry
            if show_error:
                messagebox.showerror("Could not attach probe geometry", str(exc), parent=self)
            if redraw:
                self._draw_probe_canvas()
            return False
        self.probe_geometry = geometry
        self._probe_static_signature = None
        self.spatial_region = None
        self._sidebar_auto_visibility = True
        self._sync_sidebar_companions()
        self._sync_unit_combo()
        if redraw:
            self._draw_probe_canvas()
        return True

    def _install_optional_drop_targets(self) -> None:
        self._optional_drop_available = False
        self._dnd_copy_action = "copy"
        self._dnd_refuse_action = "refuse_drop"
        try:
            from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD

            TkinterDnD.require(self._app_root)
            self._dnd_copy_action = COPY
            self._dnd_refuse_action = REFUSE_DROP
            for widget, resource in (
                (self.probe_canvas, "probe"),
                (self.tuning_curve_canvas, "tuning"),
            ):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind(
                    "<<Drop>>",
                    lambda event, target=resource: self._on_optional_file_drop(
                        target, event
                    ),
                )
        except (ImportError, RuntimeError, tk.TclError):
            return
        self._optional_drop_available = True

    def _on_optional_file_drop(self, resource: str, event: object) -> str:
        copy_action = getattr(self, "_dnd_copy_action", "copy")
        refuse_action = getattr(self, "_dnd_refuse_action", "refuse_drop")
        if resource not in {"probe", "tuning"}:
            return refuse_action
        visible = (
            self.show_probe_layout_var.get()
            if resource == "probe"
            else self.show_tuning_curve_var.get()
        )
        if not visible:
            return refuse_action
        raw_data = getattr(event, "data", "")
        try:
            paths = tuple(Path(value) for value in self.tk.splitlist(raw_data))
        except tk.TclError:
            paths = ()
        if len(paths) != 1:
            messagebox.showerror(
                "Could not attach file",
                "Drop exactly one file at a time.",
                parent=self,
            )
            return refuse_action
        if resource == "probe":
            loaded = self._load_probe_geometry_path(paths[0])
        else:
            loaded = self._load_tuning_curve_path(paths[0])
        return copy_action if loaded else refuse_action

    def _sync_optional_menu_states(self) -> None:
        menu = getattr(self, "_file_menu", None)
        if menu is None:
            return
        try:
            menu.entryconfigure(
                "Attach Probe Geometry…",
                state="normal" if self.show_probe_layout_var.get() else "disabled",
            )
            menu.entryconfigure(
                "Attach Tuning Curves…",
                state="normal" if self.show_tuning_curve_var.get() else "disabled",
            )
        except tk.TclError:
            return

    def _sync_optional_view_visibility(self, *, redraw: bool = True) -> None:
        if not self.show_probe_layout_var.get():
            self.spatial_region = None
            self.probe_geometry = None
            self._probe_static_signature = None

        if not self.show_tuning_curve_var.get():
            self.tuning_curve_data = None
            self._tuning_curve_error = None
            self._tuning_curve_candidate = None
            self._tuning_processed_cache = None
            self._tuning_scale_cache = None
        if not self.show_waveform_var.get():
            self._close_waveform_zoom(refocus=False)
            had_waveform_state = any(
                value is not None
                for value in (
                    self.waveform_payload,
                    self._waveform_payload_key,
                    self._waveform_loading_key,
                    self._waveform_error,
                    self._waveform_error_key,
                )
            )
            if had_waveform_state:
                self._waveform_generation += 1
            self.waveform_payload = None
            self._waveform_payload_key = None
            self._waveform_loading_key = None
            self._waveform_error = None
            self._waveform_error_key = None
            self.waveform_subtitle_label.configure(text="")
            self.waveform_canvas.delete("all")
            self.waveform_zoom_subtitle_label.configure(text="")
            self.waveform_zoom_canvas.delete("all")
        self._sync_sidebar_companions()
        self._sync_tuning_collapsed_state(schedule_redraw=False)
        self._layout_rf_and_tuning()
        self._sync_optional_menu_states()
        self._sync_loading_progress()
        if redraw:
            self._draw_probe_canvas()
            self._draw_tuning_curve()
            if self.show_waveform_var.get():
                self._draw_waveform()

    def _effective_tuning_plot_mode(self) -> str:
        mode = self.tuning_plot_mode_var.get()
        if mode == "Auto":
            return "Polar" if self.polar_layout_var.get() else "Line"
        return mode if mode in {"Polar", "Line"} else "Line"

    def _processed_tuning_values(
        self,
        cluster_id: int,
        rates: Sequence[float],
    ) -> tuple[tuple[float, ...], tuple[float, ...]]:
        bins = normalize_hd_bin_count(self.tuning_display_bins_var.get())
        smoothing = bool(self.tuning_smoothing_var.get())
        sigma = float(self.tuning_smooth_sigma_var.get())
        key = (
            self.tuning_curve_data.path if self.tuning_curve_data is not None else None,
            int(cluster_id),
            bins,
            smoothing,
            sigma,
        )
        cached = self._tuning_processed_cache
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        processed = (
            self.tuning_curve_data.processed_for(
                cluster_id,
                bins,
                smoothing=smoothing,
                sigma=sigma,
            )
            if self.tuning_curve_data is not None
            else None
        )
        if processed is None:
            centers, values = processed_tuning_curve(
                rates,
                bins,
                smoothing=smoothing,
                sigma=sigma,
            )
        else:
            centers, values = processed
        self._tuning_processed_cache = (key, centers, values)
        return centers, values

    def _shared_tuning_scale_high(self) -> float:
        data = self.tuning_curve_data
        if data is None:
            return 0.0
        bins = normalize_hd_bin_count(self.tuning_display_bins_var.get())
        smoothing = bool(self.tuning_smoothing_var.get())
        sigma = float(self.tuning_smooth_sigma_var.get())
        cached = self._tuning_scale_cache
        if (
            cached is not None
            and cached[0] is data
            and cached[1:4] == (bins, smoothing, sigma)
        ):
            return float(cached[4])

        high = 0.0
        for cluster_id in data.curves:
            processed = data.processed_for(
                cluster_id,
                bins,
                smoothing=smoothing,
                sigma=sigma,
            )
            if processed is not None:
                high = max(high, tuning_rate_peak(processed[1]))
        self._tuning_scale_cache = (data, bins, smoothing, sigma, high)
        return high

    def _set_tuning_hd_class_label(self, hd_class: int | None) -> None:
        if not hasattr(self, "tuning_hd_class_label"):
            return
        if hd_class == 1:
            self.tuning_hd_class_label.configure(text="1", style="HDClass1.TLabel")
            self.tuning_hd_class_label.grid()
        elif hd_class == 2:
            self.tuning_hd_class_label.configure(text="2", style="HDClass2.TLabel")
            self.tuning_hd_class_label.grid()
        elif hd_class == 3:
            self.tuning_hd_class_label.configure(text="3", style="HDClass3.TLabel")
            self.tuning_hd_class_label.grid()
        else:
            self.tuning_hd_class_label.configure(text="", style="Panel.TLabel")
            self.tuning_hd_class_label.grid_remove()

    def _show_tuning_provenance(self) -> None:
        data = self.tuning_curve_data
        if data is None:
            return
        metadata = data.metadata
        rows = [("File", data.path.name)]
        if metadata is None:
            rows.extend(
                (
                    ("Schema", "Legacy"),
                    ("Timing / occupancy", "Not recorded"),
                )
            )
        else:
            rows.extend(
                (
                    ("Schema", "2"),
                    ("Timestamp", metadata.timestamp_reference or "Not recorded"),
                    ("Timebase", metadata.timebase or "Not recorded"),
                    ("Direction", metadata.angle_convention_note or "Not recorded"),
                )
            )
            if metadata.feature_fs_hz is not None:
                rows.append(("Tracking", f"{metadata.feature_fs_hz:g} Hz"))
            classification = metadata.classification
            if classification is not None:
                rows.append(("Classification", classification.method or "Not recorded"))
                if classification.rayleigh_alpha is not None:
                    rows.append(("Rayleigh α", f"{classification.rayleigh_alpha:g}"))
                if classification.shuffle_alpha is not None:
                    rows.append(("Shuffle α", f"{classification.shuffle_alpha:g}"))
                if classification.kappa_cutoff is not None:
                    rows.append(("Class 3 κ cutoff", f"{classification.kappa_cutoff:g}"))
                if classification.num_shuffle is not None:
                    rows.append(("Shuffles", str(classification.num_shuffle)))
            ttl_qc = metadata.ttl_qc
            if ttl_qc is not None:
                if ttl_qc.ttl_pulse_count is not None:
                    rows.append(("Motive trigger TTLs", str(ttl_qc.ttl_pulse_count)))
                if ttl_qc.measured_rate_hz is not None:
                    rows.append(("Measured rate", f"{ttl_qc.measured_rate_hz:g} Hz"))
                if ttl_qc.median_period_s is not None:
                    rows.append(("Median period", f"{ttl_qc.median_period_s:g} s"))
                if ttl_qc.camera_input_channel is not None:
                    rows.append(("Camera input", str(ttl_qc.camera_input_channel)))
                if ttl_qc.camera_ttl_threshold is not None:
                    rows.append(("TTL threshold", f"{ttl_qc.camera_ttl_threshold:g}"))
                if ttl_qc.camera_ttl_active_high is not None:
                    rows.append(
                        (
                            "TTL polarity",
                            "Active high" if ttl_qc.camera_ttl_active_high else "Active low",
                        )
                    )
                if (
                    ttl_qc.matched_motive_frame_count is not None
                    and ttl_qc.motive_frame_count_raw is not None
                ):
                    rows.append(
                        (
                            "Matched frames",
                            f"{ttl_qc.matched_motive_frame_count} / {ttl_qc.motive_frame_count_raw}",
                        )
                    )
                if ttl_qc.frame_alignment_policy_applied is not None:
                    rows.append(
                        ("Alignment", ttl_qc.frame_alignment_policy_applied)
                    )
                if ttl_qc.dropped_motive_frame_ids:
                    rows.append(
                        (
                            "Dropped frame IDs",
                            ", ".join(str(value) for value in ttl_qc.dropped_motive_frame_ids),
                        )
                    )
                if ttl_qc.frame_timestamp_mapping is not None:
                    rows.append(("Frame mapping", ttl_qc.frame_timestamp_mapping))
        raw_rates = data.rates_for(self._selected_unit_id_value())
        if raw_rates is not None:
            try:
                _angles, rates = self._processed_tuning_values(
                    self._selected_unit_id_value(), raw_rates
                )
            except (ImportError, ValueError):
                rates = ()
            missing_bins = sum(
                not math.isfinite(float(rate)) for rate in rates
            )
            if missing_bins:
                rows.append(("Bins without occupancy", str(missing_bins)))
        label_width = max(len(label) for label, _value in rows)
        messagebox.showinfo(
            "Tuning Provenance",
            "\n".join(f"{label:<{label_width}}   {value}" for label, value in rows),
            parent=self,
        )

    def _draw_tuning_placeholder(self, title: str, detail: str) -> None:
        canvas = self.tuning_curve_canvas
        width = max(canvas.winfo_width(), 280)
        height = max(canvas.winfo_height(), 220)
        offers_attach = title in {"No tuning curves", "Could not load tuning curves"}
        canvas.create_text(
            width / 2,
            height / 2 - 28 if offers_attach else height / 2 - 12,
            text=title,
            fill="#1d1d1f",
            font=("TkDefaultFont", 13, "bold"),
        )
        if detail:
            canvas.create_text(
                width / 2,
                height / 2 + 4 if offers_attach else height / 2 + 22,
                text=detail,
                width=width - 32,
                justify="center",
                fill="#6e6e73",
                font=("TkDefaultFont", 10),
            )
        if offers_attach and hasattr(self, "tuning_attach_button"):
            canvas.create_window(
                width / 2,
                height / 2 + (48 if detail else 12),
                window=self.tuning_attach_button,
            )

    def _draw_tuning_curve(self) -> None:
        if self._tuning_auto_visibility and self.tuning_collapsed_var.get() != (
            self.tuning_curve_data is None and self._tuning_curve_error is None
        ):
            self._sync_tuning_collapsed_state(schedule_redraw=False)
        if (
            not hasattr(self, "tuning_curve_canvas")
            or not self.show_tuning_curve_var.get()
            or self.tuning_collapsed_var.get()
        ):
            return
        self.tuning_curve_status_label.configure(text="")
        self._set_tuning_hd_class_label(None)
        canvas = self.tuning_curve_canvas
        canvas.delete("all")
        cluster_id = self._selected_unit_id_value()
        if hasattr(self, "tuning_cluster_label"):
            self.tuning_cluster_label.configure(text=f"Cluster {cluster_id}")
        filter_status = self._unit_filter_status(cluster_id)
        if filter_status is not None and not self._local_unit_is_visible(
            cluster_id
        ):
            if hasattr(self, "tuning_provenance_button"):
                self.tuning_provenance_button.grid_remove()
            self._draw_tuning_placeholder("Unit filtered", filter_status)
            return
        data = self.tuning_curve_data
        if data is None:
            if hasattr(self, "tuning_provenance_button"):
                self.tuning_provenance_button.grid_remove()
            if self._tuning_curve_error:
                self._draw_tuning_placeholder("Could not load tuning curves", self._tuning_curve_error)
            else:
                self._draw_tuning_placeholder("No tuning curves", "")
            return

        if hasattr(self, "tuning_provenance_button"):
            self.tuning_provenance_button.grid()

        rf_unit_ids = self._workspace_unit_ids()
        if rf_unit_ids is None:
            rf_unit_ids = self._local_visible_unit_ids()
        if cluster_id not in rf_unit_ids:
            self._draw_tuning_placeholder(
                f"Cluster {cluster_id} skipped",
                "No open RF map contains this cluster.",
            )
            return
        raw_rates = data.rates_for(cluster_id)
        if raw_rates is None:
            self._draw_tuning_placeholder(
                f"No tuning curve for cluster {cluster_id}",
                "The selected RF unit is not present in this tuning file.",
            )
            return
        self._set_tuning_hd_class_label(data.hd_class_for(cluster_id))
        try:
            angles_deg, rates = self._processed_tuning_values(cluster_id, raw_rates)
            scale_high = (
                self._shared_tuning_scale_high()
                if self.tuning_compare_scale_var.get()
                else tuning_rate_peak(rates)
            )
        except (ImportError, ValueError) as exc:
            self._draw_tuning_placeholder("Could not plot tuning curve", str(exc))
            return

        if self._effective_tuning_plot_mode() == "Polar":
            self._draw_tuning_polar(angles_deg, rates, cluster_id, scale_high)
        else:
            self._draw_tuning_line(angles_deg, rates, cluster_id, scale_high)

    def _draw_tuning_line(
        self,
        angles_deg: Sequence[float],
        rates: Sequence[float],
        cluster_id: int,
        scale_high: float | None = None,
    ) -> None:
        canvas = self.tuning_curve_canvas
        width = max(canvas.winfo_width(), 280)
        height = max(canvas.winfo_height(), 220)
        left, right, top, bottom = 54.0, width - 16.0, 18.0, height - 44.0
        plot_width = max(1.0, right - left)
        plot_height = max(1.0, bottom - top)
        current_high = tuning_rate_peak(rates)
        high = max(
            current_high,
            float(scale_high) if scale_high is not None else current_high,
        )
        denominator = high if high > 1e-12 else 1.0
        centered_angles, centered_rates = center_tuning_curve_on_zero(
            angles_deg,
            rates,
        )
        canvas.create_line(left, top, left, bottom, right, bottom, fill="#98a2b3")
        for angle, label in zip(
            (-180, -90, 0, 90, 180),
            ("180", "270", "0", "90", "180"),
        ):
            x = left + plot_width * (angle + 180.0) / 360.0
            canvas.create_line(x, bottom, x, bottom + 4, fill="#98a2b3")
            canvas.create_text(x, bottom + 16, text=label, fill="#667085", font=("TkDefaultFont", 10))
        tick_fractions = (0.0, 0.5, 1.0) if high > 1e-12 else (0.0,)
        for fraction in tick_fractions:
            y = bottom - plot_height * fraction
            if fraction:
                canvas.create_line(left, y, right, y, fill="#eaecf0", dash=(3, 3))
            canvas.create_text(
                left - 7,
                y,
                anchor="e",
                text=f"{high * fraction:.3g}",
                fill="#667085",
                font=("TkDefaultFont", 10),
            )
        segments: list[list[float]] = []
        points: list[float] = []
        for angle, rate in zip(centered_angles, centered_rates):
            if not math.isfinite(float(rate)):
                if points:
                    segments.append(points)
                    points = []
                continue
            normalized = max(0.0, float(rate)) / denominator
            points.extend(
                (
                    left + plot_width * (float(angle) + 180.0) / 360.0,
                    bottom - plot_height * normalized,
                )
            )
        if points:
            segments.append(points)
        for points in segments:
            if len(points) >= 4:
                canvas.create_line(*points, fill="#1570ef", width=2, joinstyle="round")
            elif len(points) == 2:
                x, y = points
                canvas.create_oval(
                    x - 3,
                    y - 3,
                    x + 3,
                    y + 3,
                    fill="#1570ef",
                    outline="",
                )
        canvas.create_text(
            (left + right) / 2,
            height - 10,
            text="Head direction (deg)",
            fill="#475467",
            font=("TkDefaultFont", 10),
        )
        canvas.create_text(
            12,
            (top + bottom) / 2,
            text="Hz",
            angle=90,
            fill="#475467",
            font=("TkDefaultFont", 10),
        )

    def _draw_tuning_polar(
        self,
        angles_deg: Sequence[float],
        rates: Sequence[float],
        cluster_id: int,
        scale_high: float | None = None,
    ) -> None:
        canvas = self.tuning_curve_canvas
        width = max(canvas.winfo_width(), 280)
        height = max(canvas.winfo_height(), 220)
        center_x = width / 2.0
        center_y = height / 2.0 + 8.0
        radius = max(30.0, min(width, height) / 2.0 - 40.0)
        current_high = tuning_rate_peak(rates)
        radial_high = max(
            current_high,
            float(scale_high) if scale_high is not None else current_high,
        )
        denominator = radial_high if radial_high > 1e-12 else 1.0
        canvas.create_oval(
            center_x - radius,
            center_y - radius,
            center_x + radius,
            center_y + radius,
            outline="#c7c9ce",
        )
        for angle, label in ((0, "0°"), (90, "90°"), (180, "180°"), (270, "270°")):
            vector_x, vector_y = head_direction_unit_vector(angle)
            canvas.create_line(
                center_x,
                center_y,
                center_x + vector_x * radius,
                center_y + vector_y * radius,
                fill="#eaecf0",
            )
            canvas.create_text(
                center_x + vector_x * (radius + 15),
                center_y + vector_y * (radius + 15),
                text=label,
                fill="#667085",
                font=("TkDefaultFont", 10),
            )

        # A single labelled radial axis states the scale without implying
        # that decorative rings are measured contours.
        scale_x, scale_y = head_direction_unit_vector(315.0)
        normal_x, normal_y = -scale_y, scale_x
        canvas.create_line(
            center_x,
            center_y,
            center_x + scale_x * radius,
            center_y + scale_y * radius,
            fill="#d2d3d7",
        )
        tick_fractions = (0.0, 0.5, 1.0) if radial_high > 1e-12 else (0.0,)
        for fraction in tick_fractions:
            tick_x = center_x + scale_x * radius * fraction
            tick_y = center_y + scale_y * radius * fraction
            canvas.create_line(
                tick_x - normal_x * 3,
                tick_y - normal_y * 3,
                tick_x + normal_x * 3,
                tick_y + normal_y * 3,
                fill="#8e8e93",
            )
            canvas.create_text(
                tick_x + normal_x * 8,
                tick_y + normal_y * 8,
                anchor="w",
                text=f"{radial_high * fraction:.3g} Hz",
                fill="#6e6e73",
                font=("TkDefaultFont", 10),
            )
        points: list[tuple[float, float] | None] = []
        for angle, rate in zip(angles_deg, rates):
            if not math.isfinite(float(rate)):
                points.append(None)
                continue
            vector_x, vector_y = head_direction_unit_vector(angle)
            scaled = radius * max(0.0, float(rate)) / denominator
            points.append((center_x + vector_x * scaled, center_y + vector_y * scaled))
        finite_points = [point for point in points if point is not None]
        if radial_high <= 1e-12 and finite_points:
            canvas.create_oval(
                center_x - 3,
                center_y - 3,
                center_x + 3,
                center_y + 3,
                fill="#1570ef",
                outline="",
            )
        elif len(finite_points) >= 3 and len(finite_points) == len(points):
            flattened = [coordinate for point in finite_points for coordinate in point]
            canvas.create_line(
                *flattened,
                *finite_points[0],
                fill="#1570ef",
                width=2,
                joinstyle="round",
            )
        elif len(finite_points) <= 2:
            for x, y in finite_points:
                canvas.create_oval(
                    x - 3,
                    y - 3,
                    x + 3,
                    y + 3,
                    fill="#1570ef",
                    outline="",
                )
        else:
            segments: list[list[tuple[float, float]]] = []
            segment: list[tuple[float, float]] = []
            for point in points:
                if point is None:
                    if segment:
                        segments.append(segment)
                        segment = []
                else:
                    segment.append(point)
            if segment:
                segments.append(segment)
            if points[0] is not None and points[-1] is not None and len(segments) > 1:
                segments[0] = segments[-1] + segments[0]
                segments.pop()
            for segment in segments:
                flattened = [coordinate for point in segment for coordinate in point]
                if len(segment) >= 2:
                    canvas.create_line(
                        *flattened,
                        fill="#1570ef",
                        width=2,
                        joinstyle="round",
                    )
                else:
                    x, y = segment[0]
                    canvas.create_oval(
                        x - 3,
                        y - 3,
                        x + 3,
                        y + 3,
                        fill="#1570ef",
                        outline="",
                    )

    def _infer_attached_channels_path(self, positions_path: Path) -> Path | None:
        sibling = positions_path.with_name("channels.csv")
        if sibling.is_file():
            return sibling
        probe_name = positions_path.parent.name
        for ancestor in positions_path.parents:
            if ancestor.name == "spike_position":
                candidate = ancestor.parent / "waveform" / probe_name / "channels.csv"
                return candidate if candidate.is_file() else None
        return None

    def _attach_probe_geometry(self) -> None:
        if not self.show_probe_layout_var.get():
            return
        path = filedialog.askopenfilename(
            parent=self,
            title="Attach probe positions",
            initialdir=str(self.data.path.parent),
            filetypes=PROBE_POSITION_FILETYPES,
        )
        if not path:
            return
        self._load_probe_geometry_path(Path(path))

    def _adn_probe_name(self) -> str | None:
        return probe_name_for_json(self.data.path) or (
            self.probe_geometry.probe_name if self.probe_geometry is not None else None
        )

    def _open_adn_annotation(self, window_type=None) -> None:
        if window_type is None:
            window_type = self._app_root._rfm_application.addons.module("roi").ROIAnnotationWindow
        if self._adn_path is None:
            messagebox.showinfo(
                "No recording session", "Open an RF file inside its recording session to save the named ROI in session/data.",
                parent=self,
            )
            return
        if self._adn_window is not None and self._adn_window.winfo_exists():
            self._adn_window.lift()
            return
        geometry = self.probe_geometry or self.data.probe_geometry()
        if geometry is None:
            self._attach_probe_geometry()
            geometry = self.probe_geometry
        if geometry is None:
            return
        try:
            # The ordinary RF view only keeps RF units. Annotation needs the
            # complete sorting result, including units without an RF export.
            full_geometry = load_probe_geometry(
                geometry.probe_name, geometry.positions_path, geometry.channels_path,
            )
            tuning = self.tuning_curve_data
            if tuning is None:
                tuning_path = discover_tuning_curve_path(self.data.path, self.settings.tuning_curve_session)
                if tuning_path is not None:
                    tuning = TuningCurveData.load(tuning_path)
            self._adn_window = window_type(
                self, full_geometry, self._adn_path, self._on_adn_saved,
                hd_classes=tuning.hd_classes if tuning is not None else {}, on_roi_changed=self._change_roi,
            )
            self._adn_window.bind("<Destroy>", self._on_adn_window_destroyed, add="+")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not open ROI annotation", str(exc), parent=self)

    def _change_roi(self, label: str, path: Path, selected: set[int]) -> None:
        remember_roi(self._app_root._rfm_settings_path.with_name("roi-name.json"), label)
        self.roi_name, self._adn_path = label, path
        self._view_menu.entryconfigure(self._roi_menu_index, label=f"Only ROI · {label}")
        self._on_adn_saved(selected)

    def _on_adn_window_destroyed(self, event: tk.Event) -> None:
        if event.widget is not self._adn_window:
            return
        self._adn_window = None
        if not self._quitting:
            # Return navigation to the plot after Aqua finishes closing the utility.
            self._focus_after = self.after_idle(self._focus_active_canvas)

    def _on_only_adn_toggled(self) -> None:
        if self.only_adn_var.get():
            probe_name = self._adn_probe_name()
            if self._adn_path is None or probe_name is None:
                self.only_adn_var.set(False)
                messagebox.showinfo(
                    "No recording session", "Open a recording with a known session and probe to filter by ROI.",
                    parent=self,
                )
                return
            try:
                self.adn_unit_ids = load_adn_units(self._adn_path, probe_name)
            except (OSError, ValueError) as exc:
                self.only_adn_var.set(False)
                messagebox.showerror("Could not load ROI units", str(exc), parent=self)
                return
        self._reconcile_unit_filter_selection()
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _on_adn_saved(self, unit_ids: set[int]) -> None:
        for window in self._ready_viewers():
            if window._adn_path == self._adn_path and window._adn_probe_name() == self._adn_probe_name():
                window.adn_unit_ids = set(unit_ids)
                window._reconcile_unit_filter_selection()
                window._update_all()

    def _on_probe_motion(self, event: tk.Event) -> None:
        canvas = self.probe_canvas
        canvas.delete("hover")
        if (
            not self.settings.show_probe_unit_info
            or self._probe_drag_start is not None
            or not self._probe_hit_points
        ):
            return
        x, y, unit = min(
            self._probe_hit_points,
            key=lambda item: (item[0] - event.x) ** 2 + (item[1] - event.y) ** 2,
        )
        if math.hypot(x - event.x, y - event.y) <= 8:
            draw_unit_tooltip(canvas, event, unit)

    def _probe_to_canvas(self, x_um: float, y_um: float) -> tuple[float, float] | None:
        transform = self._probe_canvas_transform
        if transform is None:
            return None
        x_min, y_min, x_scale, y_scale = transform
        height = max(self.probe_canvas.winfo_height(), 2)
        margin = 14.0
        return margin + (x_um - x_min) * x_scale, height - margin - (y_um - y_min) * y_scale

    def _canvas_to_probe(self, canvas_x: float, canvas_y: float) -> tuple[float, float] | None:
        transform = self._probe_canvas_transform
        if transform is None:
            return None
        x_min, y_min, x_scale, y_scale = transform
        if x_scale <= 0 or y_scale <= 0:
            return None
        height = max(self.probe_canvas.winfo_height(), 2)
        margin = 14.0
        return (
            x_min + (canvas_x - margin) / x_scale,
            y_min + (height - margin - canvas_y) / y_scale,
        )

    def _draw_probe_canvas(self) -> None:
        if not hasattr(self, "probe_canvas"):
            return
        self._sync_sidebar_companions()
        if self.probe_collapsed_var.get():
            return
        canvas = self.probe_canvas
        if not self.show_probe_layout_var.get():
            return
        geometry = self.probe_geometry
        compact = geometry is None
        requested_height = 120 if compact else 330
        self.probe_section.rowconfigure(1, weight=0 if compact else 1)
        self.sidebar_frame.rowconfigure(
            self._probe_section_row,
            weight=0 if compact else 1,
        )
        if int(float(canvas.cget("height"))) != requested_height:
            canvas.configure(height=requested_height)
        width = max(canvas.winfo_width(), 220)
        height = max(canvas.winfo_height(), 120 if compact else 200)
        if geometry is None:
            self._probe_hit_points = []
            self._probe_canvas_transform = None
            signature = ("missing", width, height)
            if signature != self._probe_static_signature:
                canvas.delete("all")
                canvas.create_text(
                    width / 2,
                    height / 2 - 18,
                    text="No probe geometry",
                    justify="center",
                    fill="#1d1d1f",
                    font=("TkDefaultFont", 12, "bold"),
                    tags=("probe-static",),
                )
                if hasattr(self, "probe_attach_button"):
                    canvas.create_window(
                        width / 2,
                        height / 2 + 20,
                        window=self.probe_attach_button,
                        tags=("probe-static",),
                    )
                self._probe_static_signature = signature
            self.spatial_status_label.configure(text="")
            self.clear_spatial_button.state(["disabled"])
            return

        available = set(self._local_visible_unit_ids())
        units = [unit for unit in geometry.units if unit.unit_id in available]
        points = [(channel.x_um, channel.y_um) for channel in geometry.channels]
        positioned_units = [
            unit
            for unit in units
            if unit.x_um is not None and unit.y_um is not None
        ]
        points.extend(
            (float(unit.x_um), float(unit.y_um))
            for unit in positioned_units
        )
        selected_id = self._selected_unit_id_value()
        selected = (
            geometry.units_by_id.get(selected_id)
            if selected_id in available
            else None
        )
        if not points:
            self._probe_hit_points = []
            self._probe_canvas_transform = None
            signature = ("no-matches", id(geometry), width, height, frozenset(available))
            if signature != self._probe_static_signature:
                canvas.delete("all")
                canvas.create_text(
                    width / 2,
                    height / 2 + 42,
                    text=(
                        "Geometry has no finite positions"
                        if units
                        else "Geometry has no visible units"
                    ),
                    fill="#667085",
                    tags=("probe-static",),
                )
                self._probe_static_signature = signature
            canvas.delete("probe-selection")
            if (
                self.spatial_region is None
                and selected is not None
                and selected.x_um is None
                and selected.y_um is None
            ):
                canvas.create_text(
                    width / 2,
                    height / 2,
                    text="NaN",
                    fill="#b42318",
                    font=("TkDefaultFont", 24, "bold"),
                    tags=("probe-selection",),
                )
            if self.spatial_region is None:
                self.spatial_status_label.configure(
                    text=f"{geometry.probe_name} · 0/{len(units)} units positioned"
                )
                self.clear_spatial_button.state(["disabled"])
            else:
                self.spatial_status_label.configure(text="No units in region")
                self.clear_spatial_button.state(["!disabled"])
            return
        region_ids = set(self._unit_navigation_ids()) if self.spatial_region is not None else set()
        signature = (
            id(geometry),
            id(self.data),
            width,
            height,
            frozenset(available),
            self.spatial_region,
            frozenset(region_ids),
        )
        if signature != self._probe_static_signature:
            canvas.delete("all")
            self._probe_hit_points = []
            xs, ys = zip(*points)
            x_min, x_max = min(xs), max(xs)
            y_min, y_max = min(ys), max(ys)
            if x_max <= x_min:
                x_min, x_max = x_min - 1.0, x_max + 1.0
            if y_max <= y_min:
                y_min, y_max = y_min - 1.0, y_max + 1.0
            margin = 14.0
            self._probe_canvas_transform = (
                x_min,
                y_min,
                (width - margin * 2.0) / (x_max - x_min),
                (height - margin * 2.0) / (y_max - y_min),
            )
            shank_colors = ("#98a2b3", "#7f8ea3", "#667085", "#475467")
            for channel in geometry.channels:
                point = self._probe_to_canvas(channel.x_um, channel.y_um)
                if point is None:
                    continue
                x, y = point
                color = shank_colors[channel.shank_id % len(shank_colors)]
                canvas.create_rectangle(
                    x - 2,
                    y - 2,
                    x + 2,
                    y + 2,
                    fill=color,
                    outline="",
                    tags=("probe-static",),
                )
            for unit in positioned_units:
                point = self._probe_to_canvas(
                    float(unit.x_um), float(unit.y_um)
                )
                if point is None:
                    continue
                x, y = point
                self._probe_hit_points.append((x, y, unit))
                in_region = unit.unit_id in region_ids
                fill = "#f79009" if in_region else "#2e90fa"
                radius = 4 if in_region else 3
                canvas.create_oval(
                    x - radius,
                    y - radius,
                    x + radius,
                    y + radius,
                    fill=fill,
                    outline="#ffffff",
                    tags=("probe-static",),
                )
            if self.spatial_region is not None:
                top_left = self._probe_to_canvas(
                    self.spatial_region.x_min, self.spatial_region.y_max
                )
                bottom_right = self._probe_to_canvas(
                    self.spatial_region.x_max, self.spatial_region.y_min
                )
                if top_left is not None and bottom_right is not None:
                    canvas.create_rectangle(
                        *top_left,
                        *bottom_right,
                        outline="#f04438",
                        width=2,
                        dash=(5, 3),
                        tags=("probe-static",),
                    )
            self._probe_static_signature = signature

        canvas.delete("probe-selection")
        if (
            selected is not None
            and selected.x_um is not None
            and selected.y_um is not None
            and (
            self.spatial_region is None or selected_id in region_ids
            )
        ):
            point = self._probe_to_canvas(
                float(selected.x_um), float(selected.y_um)
            )
            if point is not None:
                x, y = point
                canvas.create_oval(
                    x - 7,
                    y - 7,
                    x + 7,
                    y + 7,
                    outline="#d92d20",
                    width=2,
                    tags=("probe-selection",),
                )
        if (
            self.spatial_region is None
            and selected is not None
            and selected.x_um is None
            and selected.y_um is None
        ):
            canvas.create_text(
                width / 2,
                height / 2,
                text="NaN",
                fill="#b42318",
                font=("TkDefaultFont", 24, "bold"),
                tags=("probe-selection",),
            )
        count = (
            len(region_ids)
            if self.spatial_region is not None
            else len(positioned_units)
        )
        if self.spatial_region is None:
            status = (
                f"{geometry.probe_name} · {count}/{len(units)} units positioned"
            )
            self.clear_spatial_button.state(["disabled"])
        elif count:
            status = f"{count} unit{'s' if count != 1 else ''} in region"
            self.clear_spatial_button.state(["!disabled"])
        else:
            status = "No units in region"
            self.clear_spatial_button.state(["!disabled"])
        self.spatial_status_label.configure(text=status)
        self._draw_probe_drag_preview()

    def _draw_probe_drag_preview(self) -> None:
        if not self._probe_drag_moved or self._probe_drag_start is None or self._probe_drag_end is None:
            return
        start = self._probe_to_canvas(*self._probe_drag_start)
        end = self._probe_to_canvas(*self._probe_drag_end)
        if start is None or end is None:
            return
        canvas = self.probe_canvas
        tag = "probe-drag-preview"
        if canvas.find_withtag(tag):
            canvas.coords(tag, *start, *end)
        else:
            canvas.create_rectangle(
                *start,
                *end,
                outline="#f04438",
                width=2,
                dash=(5, 3),
                tags=(tag,),
            )
        canvas.tag_raise(tag)

    def _on_probe_press(self, event: tk.Event) -> None:
        self.probe_canvas.delete("hover")
        point = self._canvas_to_probe(float(event.x), float(event.y))
        self._probe_drag_start = point
        self._probe_drag_end = None
        self._probe_press_canvas = (float(event.x), float(event.y))
        self._probe_drag_moved = False
        self.probe_canvas.delete("probe-drag-preview")

    def _on_probe_drag(self, event: tk.Event) -> None:
        start_canvas = self._probe_press_canvas
        if start_canvas is None:
            return
        # Once a drag starts, returning near the press point is still a drag.
        self._probe_drag_moved |= math.hypot(event.x - start_canvas[0], event.y - start_canvas[1]) >= 4.0
        self._probe_drag_end = self._canvas_to_probe(float(event.x), float(event.y))
        self._draw_probe_drag_preview()

    def _on_probe_release(self, event: tk.Event) -> None:
        self._on_probe_drag(event)
        start = self._probe_drag_start
        end = self._probe_drag_end
        moved = self._probe_drag_moved
        self._probe_drag_start = None
        self._probe_drag_end = None
        self._probe_press_canvas = None
        self._probe_drag_moved = False
        self.probe_canvas.delete("probe-drag-preview")
        if self.probe_geometry is None and not moved:
            self._attach_probe_geometry()
            return
        if start is None or end is None or self.probe_geometry is None:
            return
        if moved:
            region = SpatialRegion.from_corners(start[0], start[1], end[0], end[1])
            self._apply_spatial_region(region)
            return

        available = set(self._local_visible_unit_ids())
        nearest: tuple[float, int] | None = None
        for unit in self.probe_geometry.units:
            if unit.unit_id not in available or unit.x_um is None or unit.y_um is None:
                continue
            point = self._probe_to_canvas(unit.x_um, unit.y_um)
            if point is None:
                continue
            distance = math.hypot(event.x - point[0], event.y - point[1])
            if nearest is None or distance < nearest[0]:
                nearest = distance, unit.unit_id
        if nearest is None:
            return
        self.spatial_region = None
        self._set_selected_unit_id(nearest[1])
        self.selected_cell = None
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _apply_spatial_region(self, region: SpatialRegion) -> None:
        self.spatial_region = region
        eligible = self._unit_navigation_ids()
        if eligible:
            selected = self._selected_unit_id_value()
            if selected not in eligible:
                center_x = (region.x_min + region.x_max) / 2.0
                center_y = (region.y_min + region.y_max) / 2.0
                positions = self.probe_geometry.units_by_id if self.probe_geometry is not None else {}
                target = min(
                    eligible,
                    key=lambda unit_id: (
                        (float(positions[unit_id].x_um) - center_x) ** 2
                        + (float(positions[unit_id].y_um) - center_y) ** 2
                        if unit_id in positions
                        and positions[unit_id].x_um is not None
                        and positions[unit_id].y_um is not None
                        else math.inf
                    ),
                )
                self._set_selected_unit_id(target)
        else:
            self.unit_idx.set(-1)
        self.selected_cell = None
        self._sync_unit_combo()
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _clear_spatial_filter(self) -> None:
        if self.spatial_region is None:
            return
        self.spatial_region = None
        self._reconcile_unit_filter_selection()
        self._sync_unit_combo()
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _sync_unit_combo(self, unit_ids: list[int] | None = None) -> None:
        if unit_ids is None:
            unit_ids = self._unit_navigation_ids()
        self._unit_combo_unit_ids = unit_ids
        local_indices = {int(unit_id): index for index, unit_id in enumerate(self.data.unit_pool)}
        local_visible = set(self._local_visible_unit_ids())
        values: list[str] = []
        for unit_id in unit_ids:
            local_index = local_indices.get(unit_id)
            if local_index is None:
                values.append(f"N/A  cluster {unit_id} — not in this session")
            elif unit_id not in local_visible:
                values.append(f"N/A  cluster {unit_id} — hidden by RF-bin filter")
            else:
                values.append(f"{local_index:03d}  cluster {unit_id}")
        self.unit_combo.configure(values=values)
        selected_unit_id = self._selected_unit_id_value()
        application = self._app_root._rfm_application
        if application.addon_runtime.has_navigation_actions and self._viewer_ready:
            state = (selected_unit_id, local_visible.intersection(unit_ids))
            if state != self._addon_navigation_state:
                self._addon_navigation_state = state
                application.schedule_navigation_actions()
        else:
            self._addon_navigation_state = None
        try:
            selected_index = unit_ids.index(selected_unit_id)
        except ValueError:
            self.unit_combo.set("")
        else:
            self.unit_combo.current(selected_index)

    def _on_unit_selected(self, _event: object | None = None) -> None:
        combo_index = self.unit_combo.current()
        unit_ids = self.__dict__.get("_unit_combo_unit_ids", [])
        if 0 <= combo_index < len(unit_ids):
            self._set_selected_unit_id(unit_ids[combo_index])
            self.selected_cell = None
            self._update_all()
            self._publish_pairing_state_if_changed()

    def _step_unit(self, delta: int) -> None:
        unit_ids = self._unit_navigation_ids()
        if not unit_ids:
            return
        selected_unit_id = self._selected_unit_id_value()
        try:
            current_index = unit_ids.index(selected_unit_id)
        except ValueError:
            selected_unit_id = self._next_union_unit_id(unit_ids, selected_unit_id)
            current_index = unit_ids.index(selected_unit_id)
        target_unit_id = unit_ids[(current_index + int(delta)) % len(unit_ids)]
        self._set_selected_unit_id(target_unit_id)
        self.selected_cell = None
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _step_timeline_bin(self, delta: int) -> None:
        max_bin = max(0, self._time_group_count() - 1)
        target = max(0, min(max_bin, self.bin_var.get() + delta))
        self.bin_var.set(target)
        self.range_start_var.set(target)
        self.range_end_var.set(target)
        self._timeline_range_anchor = target
        self._sync_time_range_controls()
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _step_time_resolution(self, delta_groups: float) -> None:
        try:
            current = float(self.time_res_ms_var.get())
        except (tk.TclError, TypeError, ValueError):
            current = self._base_bin_ms()
        source_bin_ms = self._base_bin_ms()
        target = max(
            source_bin_ms,
            min(self._total_time_ms(), current + delta_groups * source_bin_ms),
        )
        self.time_res_ms_var.set(format_ms(target))
        self._on_time_resolution_changed()

    def _clear_timeline_selection(self) -> None:
        self._timeline_range_anchor = None
        self.bin_var.set(0)
        self.range_start_var.set(0)
        self.range_end_var.set(max(0, self._time_group_count() - 1))
        self._sync_time_range_controls()
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _on_value_mode_changed(self, _event: object | None = None) -> None:
        value_mode = self.value_mode_var.get()
        if not self.data.supports_value_mode(value_mode):
            self.value_mode_var.set(VALUE_MODE_COUNT)
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _on_range_changed(self, _event: object | None = None) -> None:
        self._normalize_control_values()
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _reset_plot_range(self) -> None:
        start_ms, end_ms = self._default_plot_time_bounds_ms(difference=self.rf_subtract_var.get())
        self.range_start_ms_var.set(format_ms(start_ms))
        self.range_end_ms_var.set(format_ms(end_ms))
        self.subtract_start_ms_var.set(format_ms(self.settings.rf_subtract_start_ms))
        self.subtract_end_ms_var.set(format_ms(self.settings.rf_subtract_end_ms))
        self._on_range_changed()

    def _on_time_resolution_changed(self, _event: object | None = None) -> None:
        previous_groups = list(getattr(self, "_last_time_groups", ()))
        if not previous_groups:
            previous_groups = [(index, index) for index in range(self.data.n_bins)]
        previous_count = len(previous_groups)
        previous_start = max(
            0,
            min(
                previous_count - 1,
                min(self.range_start_var.get(), self.range_end_var.get()),
            ),
        )
        previous_end = max(
            0,
            min(
                previous_count - 1,
                max(self.range_start_var.get(), self.range_end_var.get()),
            ),
        )
        source_start = previous_groups[previous_start][0]
        source_end = previous_groups[previous_end][1]
        previous_bin = max(0, min(previous_count - 1, self.bin_var.get()))
        active_source_group = previous_groups[previous_bin]
        active_source_bin = (active_source_group[0] + active_source_group[1]) // 2
        was_full_timeline = (
            previous_start == 0
            and previous_end == previous_count - 1
        )
        self._timeline_range_anchor = None
        self._normalize_control_values()
        new_groups = list(self._last_time_groups)
        if was_full_timeline:
            self.range_start_var.set(0)
            self.range_end_var.set(len(new_groups) - 1)
        else:
            self.range_start_var.set(display_group_index_for_source_bin(new_groups, source_start))
            self.range_end_var.set(display_group_index_for_source_bin(new_groups, source_end))
        self.bin_var.set(display_group_index_for_source_bin(new_groups, active_source_bin))
        self._update_all()
        self._publish_pairing_state_if_changed()

    def _on_control_changed(self, _event: object | None = None) -> None:
        if self._pair_apply_in_progress:
            return
        self._normalize_control_values()
        self._update_all(update_optional_views=False)
        self._publish_pairing_state_if_changed()

    def _on_spatial_format_changed(self) -> None:
        self._timeline_preview_cache_key = None
        self._timeline_preview_images = {}
        self._on_control_changed()
        if self._active_tab_key() in {"rf", "results"} and self.tuning_plot_mode_var.get() == "Auto":
            self._draw_tuning_curve()

    def _on_tab_changed(self, _event: object | None = None) -> None:
        if not self._pair_apply_in_progress:
            self._update_all()
            self._publish_pairing_state_if_changed()

    def _on_saved_results_changed(self) -> None:
        self._draw_active_tab(update_optional_views=False)

    def _show_inspector(self) -> None:
        self._update_cell_label()
        self._sync_inspector_results()
        self.inspector_window.show()

    def _sync_inspector_results(self) -> None:
        pane = self.results_pane
        pane.unit_id = self._selected_unit_id_value() if self._selected_local_unit_index() is not None else None
        layers = self._shown_rf_overlay_layers()
        if self._active_tab_key() == "rf" and self.settings.rf_result_overlay_enabled and layers:
            pane.update_details(layers=layers, include_statistics=True)
        else:
            pane.update_details(include_statistics=True)
        self.inspector_window.set_results(
            pane.details.get(), summaries=pane.summaries, unit_id=pane.unit_id,
        )

    def _sync_context_controls(self) -> None:
        if not hasattr(self, "rgb_mode_toggle"):
            return
        tab = self._active_tab_key()
        results = tab == "results"
        self.plot_controls_frame.grid()
        for widget in (self.value_mode_combo, self.time_res_spin,
                       self.range_start_spin, self.range_end_spin,
                       self.subtract_start_spin, self.subtract_end_spin,
                       self.reset_plot_range_button, self.smooth_spin):
            widget.state(["disabled"] if results else ["!disabled"])
        if hasattr(self, "results_pane"):
            if tab in {"rf", "results"}:
                page = self.results_pane if results else self.rf_tab_frame
                self.rf_split_container.grid(in_=page, row=0, column=0, sticky="nsew")
                # The shared frame is a Notebook sibling of both pages. Keep
                # it above the newly selected page as well as inside its grid.
                self.rf_split_container.lift()
            else:
                self.rf_split_container.grid_remove()
            if results:
                self.rf_map_caption.grid_remove()
                self.results_pane.controls.grid(row=0, column=0, sticky="ew")
            else:
                self.results_pane.controls.grid_remove()
                self.rf_map_caption.grid()
        if self.data.supports_value_mode(VALUE_MODE_RATE):
            self.rate_notice_label.grid_remove()
        else:
            self.rate_notice_label.grid(row=3, column=0, columnspan=9, sticky="w", pady=(6, 0))
        for frame in (
            self.range_controls_frame,
            self.delay_controls_frame,
            self.timeline_context_frame,
        ):
            frame.grid_remove()
        tab = self._active_tab_key()
        if tab == "delay":
            self.delay_controls_frame.grid(row=0, column=7, sticky="w")
            self.rgb_mode_toggle.state(["!disabled"])
        elif tab == "timeline":
            self.timeline_context_frame.grid(row=0, column=7, sticky="w")
            self.rgb_mode_toggle.state(["disabled"])
        else:
            difference = self.rf_subtract_var.get()
            second_row = self._rf_range_uses_second_row()
            self.range_controls_frame.grid(
                row=1 if second_row else 0,
                column=0 if second_row else 7,
                columnspan=9 if second_row else 1,
                sticky="w",
                pady=(7, 0) if second_row else 0,
            )
            for widget in (
                self.range_open_label, self.range_start_unit_label,
                self.subtract_controls_frame,
            ):
                widget.grid() if difference else widget.grid_remove()
            self.range_end_unit_label.configure(text="ms)" if difference else "ms")
            self.rgb_mode_toggle.state(["disabled"])
        self._sync_display_controls()

    def _rf_range_uses_second_row(self) -> bool:
        # Keep all four time inputs and the display toggle reachable at the
        # minimum window width, including when returning to ordinary sum mode.
        minimum_width = 830 if self._mac_workspace else 1100
        return self.rf_subtract_var.get() or self.plot_controls_frame.winfo_width() < minimum_width

    def _schedule_redraw(self, _event: object | None = None) -> None:
        if self._redraw_after is not None:
            self.after_cancel(self._redraw_after)
        self._redraw_after = self.after(40, self._run_scheduled_redraw)

    def _run_scheduled_redraw(self) -> None:
        self._redraw_after = None
        self._draw_active_tab()

    def _schedule_optional_redraw(self, view: str) -> None:
        if view not in {"probe", "tuning"}:
            return
        self._optional_redraw_dirty.add(view)
        if self._optional_redraw_after is not None:
            try:
                self.after_cancel(self._optional_redraw_after)
            except tk.TclError:
                pass
        self._optional_redraw_after = self.after(
            60, self._run_scheduled_optional_redraw
        )

    def _run_scheduled_optional_redraw(self) -> None:
        self._optional_redraw_after = None
        dirty = set(self._optional_redraw_dirty)
        self._optional_redraw_dirty.clear()
        if "probe" in dirty:
            self._draw_probe_canvas()
        if "tuning" in dirty and self._active_tab_key() in {"rf", "results"}:
            self._draw_tuning_curve()

    def _timeline_scroll_set(self, first: str, last: str) -> None:
        if hasattr(self, "timeline_scrollbar"):
            self.timeline_scrollbar.set(first, last)
        if self._restoring_timeline_scroll:
            return
        try:
            first_value = float(first)
            last_value = float(last)
        except ValueError:
            return
        progress = timeline_scroll_progress(first_value, last_value)
        if progress is not None:
            self._timeline_scroll_fraction = progress

    def _timeline_yview(self, *args: object) -> None:
        canvas = self.canvases.get("timeline")
        if canvas is None:
            return
        canvas.yview(*args)
        self._remember_timeline_scroll()
        self._publish_pairing_state_if_changed()

    def _remember_timeline_scroll(self) -> None:
        canvas = self.canvases.get("timeline")
        if canvas is None:
            return
        try:
            first, last = canvas.yview()
        except tk.TclError:
            return
        progress = timeline_scroll_progress(first, last)
        if progress is not None:
            self._timeline_scroll_fraction = progress

    def _restore_timeline_scroll(self) -> None:
        canvas = self.canvases.get("timeline")
        if canvas is None:
            return
        try:
            first, last = canvas.yview()
        except tk.TclError:
            return
        offset = timeline_scroll_offset(self._timeline_scroll_fraction, first, last)
        if offset is None:
            return
        self._restoring_timeline_scroll = True
        try:
            canvas.yview_moveto(offset)
        finally:
            self._restoring_timeline_scroll = False

    def _on_timeline_mousewheel(self, event: tk.Event, *, precise: bool = False) -> str:
        canvas = self.canvases.get("timeline")
        if canvas is None:
            return "break"
        if precise:
            scroll_canvas_precise(canvas, event.delta)
        elif getattr(event, "num", None) == 4:
            units = -3
        elif getattr(event, "num", None) == 5:
            units = 3
        else:
            delta = int(getattr(event, "delta", 0) or 0)
            if delta == 0:
                return "break"
            units = -1 * (delta // 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
            units *= 3
        if not precise:
            canvas.yview_scroll(units, "units")
        self._remember_timeline_scroll()
        self._publish_pairing_state_if_changed()
        return "break"

    def _normalize_control_values(self) -> None:
        time_groups = self._time_groups()
        time_count = max(1, len(time_groups))
        max_bin = max(0, time_count - 1)
        for var in (self.bin_var, self.range_start_var, self.range_end_var):
            try:
                value = int(var.get())
            except (tk.TclError, ValueError):
                value = 0
            var.set(max(0, min(max_bin, value)))
        for start_var, end_var in (
            (self.range_start_ms_var, self.range_end_ms_var),
            (self.subtract_start_ms_var, self.subtract_end_ms_var),
        ):
            start, end = self._source_bins_for_time_controls(start_var, end_var)
            start_var.set(format_ms(self.data.time_bin_edges[start] * 1000.0))
            end_var.set(format_ms(self.data.time_bin_edges[end + 1] * 1000.0))
        if self._timeline_range_anchor is not None:
            self._timeline_range_anchor = max(0, min(max_bin, self._timeline_range_anchor))
        self._x_target_bins()
        self._y_target_bins()
        self._smooth_radius()
        self._sync_time_control_ranges()
        self._last_time_group_count = time_count
        self._last_time_groups = list(time_groups)
        selected_cell = self.selected_cell
        if selected_cell is not None:
            y_start, y_end, x_start, x_end = selected_cell
            self.selected_cell = self._cell_for_pairing_midpoint(
                (float(y_start) + float(y_end)) / 2.0,
                (float(x_start) + float(x_end)) / 2.0,
            )

    def _parse_time_control(self, variable: tk.StringVar, fallback: float) -> float:
        try:
            return float(variable.get())
        except (tk.TclError, TypeError, ValueError):
            return fallback

    def _default_plot_time_bounds_ms(self, *, difference: bool | None = None) -> tuple[float, float]:
        settings = self.settings
        difference = settings.rf_subtract if difference is None else difference
        start, end = self._snap_time_range_to_bins(
            settings.rf_difference_start_ms if difference else settings.rf_sum_start_ms,
            settings.rf_difference_end_ms if difference else settings.rf_sum_end_ms,
        )
        return (
            self.data.time_bin_edges[start] * 1000.0,
            self.data.time_bin_edges[end + 1] * 1000.0,
        )

    def _snap_time_range_to_bins(self, requested_start: float, requested_end: float) -> AxisGroup:
        edges_ms = [edge * 1000.0 for edge in self.data.time_bin_edges]
        axis_start, axis_end = edges_ms[0], edges_ms[-1]
        requested_start = max(axis_start, min(axis_end, requested_start))
        requested_end = max(axis_start, min(axis_end, requested_end))
        if requested_start > requested_end:
            requested_start, requested_end = requested_end, requested_start

        start_edge = min(
            range(self.data.n_bins),
            key=lambda index: abs(edges_ms[index] - requested_start),
        )
        end_edge = min(
            range(1, self.data.n_bins + 1),
            key=lambda index: abs(edges_ms[index] - requested_end),
        )
        if end_edge <= start_edge:
            if requested_start >= axis_end:
                start_edge, end_edge = self.data.n_bins - 1, self.data.n_bins
            elif requested_end <= axis_start:
                start_edge, end_edge = 0, 1
            else:
                end_edge = min(self.data.n_bins, start_edge + 1)
        return start_edge, end_edge - 1

    def _source_bins_for_time_controls(
        self,
        start_var: tk.StringVar | None = None,
        end_var: tk.StringVar | None = None,
    ) -> AxisGroup:
        # Rendering and filtering read this range while a user may be typing.
        # Only _normalize_control_values commits snapped values to the fields.
        start_var = self.range_start_ms_var if start_var is None else start_var
        end_var = self.range_end_ms_var if end_var is None else end_var
        edges_ms = [edge * 1000.0 for edge in self.data.time_bin_edges]
        axis_start, axis_end = edges_ms[0], edges_ms[-1]
        requested_start = self._parse_time_control(start_var, axis_start)
        requested_end = self._parse_time_control(end_var, axis_end)
        return self._snap_time_range_to_bins(requested_start, requested_end)

    def _source_bins_for_subtract_controls(self) -> AxisGroup:
        return self._source_bins_for_time_controls(
            self.subtract_start_ms_var, self.subtract_end_ms_var,
        )

    def _rf_subtraction_range(self) -> AxisGroup | None:
        if not self.rf_subtract_var.get():
            return None
        return self._source_bins_for_subtract_controls()

    def _sync_time_range_controls(self) -> None:
        # Timeline selection is intentionally independent of the RF sum range
        # shown in the top bar.
        count = self._time_group_count()
        max_bin = max(0, count - 1)
        self.range_start_var.set(max(0, min(max_bin, self.range_start_var.get())))
        self.range_end_var.set(max(0, min(max_bin, self.range_end_var.get())))

    def _active_tab_key(self) -> str:
        if not hasattr(self, "notebook"):
            return "rf"
        selected = self.notebook.select()
        return self._tab_keys.get(str(selected), "rf")

    def _draw_active_tab(self, *, update_optional_views: bool = True) -> None:
        key = self._active_tab_key()
        if self._selected_local_unit_index() is None:
            self._draw_unavailable_unit("rf" if key == "results" else key)
            self.results_pane.set_unit(None)
            self.inspector_window.set_results("")
            if key in {"rf", "results"}:
                self._draw_tuning_curve()
            if self.show_waveform_var.get():
                self.waveform_subtitle_label.configure(text="")
                self._draw_unavailable_unit("waveform")
                if self._waveform_zoomed:
                    self.waveform_zoom_subtitle_label.configure(text="")
                    self._draw_unavailable_unit(
                        "waveform",
                        canvas=self.waveform_zoom_canvas,
                    )
            return
        if key == "results":
            self.results_pane.set_unit(self._selected_unit_id_value())
            self._draw_rf()
            if self.inspector_window.winfo_viewable():
                self._sync_inspector_results()
            else:
                self.inspector_window.set_results(self.results_pane.details.get())
            if update_optional_views:
                self._draw_tuning_curve()
                self._draw_waveform()
            return
        if key == "rf":
            self._draw_rf()
            if update_optional_views:
                self._draw_tuning_curve()
        elif key == "delay":
            self._draw_rgb() if self.rgb_mode_var.get() else self._draw_delay()
        elif key == "timeline":
            self._draw_timeline()
        if update_optional_views and self.show_waveform_var.get():
            self._draw_waveform()
        if self.inspector_window.winfo_viewable():
            self._sync_inspector_results()

    def _request_waveform_payload(self) -> None:
        if not self.show_waveform_var.get():
            self._sync_loading_progress()
            return
        key = (
            self._selected_unit_id_value(),
            self.waveform_channel_mode_var.get(),
        )
        if self._waveform_loading_key == key:
            return
        if self._waveform_payload_key == key or self._waveform_error_key == key:
            if self._waveform_loading_key is not None:
                self._waveform_generation += 1
                self._waveform_loading_key = None
                self._waveform_pending_request = None
                self._sync_loading_progress()
            return
        self._waveform_generation += 1
        self._waveform_loading_key = key
        self._waveform_pending_request = (self._waveform_generation, self.data, key)
        self._start_waveform_load()
        self._schedule_waveform_result_poll()
        self._sync_loading_progress()

    def _start_waveform_load(self) -> None:
        if self._waveform_worker_running or self._waveform_pending_request is None:
            return
        generation, data, key = self._waveform_pending_request
        self._waveform_pending_request = None
        if self._quitting or generation != self._waveform_generation:
            return
        self._waveform_worker_running = True
        result_queue = self._waveform_result_queue

        def load() -> None:
            payload = None
            error = None
            try:
                payload = data.waveform_plot_payload(key[0], key[1])
            except Exception as exc:
                error = str(exc)
            finally:
                result_queue.put(WaveformLoadResult(generation, data.path, key, payload, error))

        threading.Thread(
            target=load,
            name=f"rfmapping-waveform-{generation}",
            daemon=True,
        ).start()

    def _schedule_waveform_result_poll(self) -> None:
        if self._waveform_poll_after is None:
            self._waveform_poll_after = self.after(
                30, self._poll_waveform_results
            )

    def _poll_waveform_results(self) -> None:
        self._waveform_poll_after = None
        current: WaveformLoadResult | None = None
        while True:
            try:
                result = self._waveform_result_queue.get_nowait()
            except queue.Empty:
                break
            self._waveform_worker_running = False
            if result.generation == self._waveform_generation:
                current = result
        self._start_waveform_load()
        if current is None:
            if (
                self._waveform_loading_key is not None or self._waveform_worker_running
            ) and not self._quitting:
                self._schedule_waveform_result_poll()
            return
        if (
            current.data_path != self.data.path
            or not self._viewer_ready
        ):
            return
        self._waveform_loading_key = None
        self._sync_loading_progress()
        if current.payload is not None:
            self.waveform_payload = current.payload
            self._waveform_payload_key = current.key
            self._waveform_error = None
            self._waveform_error_key = None
        else:
            self.waveform_payload = None
            self._waveform_payload_key = None
            self._waveform_error = current.error or "No waveform"
            self._waveform_error_key = current.key
        if self.show_waveform_var.get():
            self._draw_waveform()

    @staticmethod
    def _draw_waveform_message(
        canvas: tk.Canvas,
        heading: str,
        detail: str,
    ) -> None:
        width = max(canvas.winfo_width(), 220)
        height = max(canvas.winfo_height(), 165)
        canvas.create_text(
            width / 2,
            height / 2 - 14,
            text=heading,
            fill="#667085",
            font=("TkDefaultFont", 11),
        )
        if detail:
            canvas.create_text(
                width / 2,
                height / 2 + 25,
                text=detail,
                fill="#667085",
                font=("TkDefaultFont", 9),
                width=max(180, width - 60),
                justify="center",
            )

    def _draw_waveform(self) -> None:
        self._request_waveform_payload()
        self._sync_sidebar_companions()
        targets = [(self.waveform_canvas, self.waveform_subtitle_label)]
        if self._waveform_zoomed:
            targets.append(
                (self.waveform_zoom_canvas, self.waveform_zoom_subtitle_label)
            )
        for canvas, subtitle_label in targets:
            self._draw_waveform_canvas(canvas, subtitle_label)

    def _draw_waveform_canvas(
        self,
        canvas: tk.Canvas,
        subtitle_label: ttk.Label,
    ) -> None:
        canvas.delete("all")
        if not self.show_waveform_var.get():
            subtitle_label.configure(text="")
            return
        key = (
            self._selected_unit_id_value(),
            self.waveform_channel_mode_var.get(),
        )
        if self._waveform_payload_key != key:
            if self._waveform_error_key == key:
                subtitle_label.configure(text="")
                error = self._waveform_error or "No waveform"
                missing = error in {
                    "No waveform",
                    "No companion data/waveform/Probe*/manifest.json was found for this RF dataset.",
                }
                self._draw_waveform_message(
                    canvas,
                    "No waveform" if missing else "Unavailable",
                    "" if missing else error,
                )
                return
            subtitle_label.configure(
                text=f"Cluster {key[0]}"
            )
            self._draw_waveform_message(
                canvas,
                "Loading…",
                "",
            )
            return

        payload = self.waveform_payload
        if payload is None:
            subtitle_label.configure(text="")
            self._draw_waveform_message(
                canvas, "No waveform", ""
            )
            return
        matrix_raw = payload.get("matrix")
        times_raw = payload.get("times_ms", payload.get("time_ms"))
        labels_raw = payload.get("channel_labels")
        if hasattr(matrix_raw, "tolist"):
            matrix_raw = matrix_raw.tolist()
        if hasattr(times_raw, "tolist"):
            times_raw = times_raw.tolist()
        if hasattr(labels_raw, "tolist"):
            labels_raw = labels_raw.tolist()
        if not (
            isinstance(matrix_raw, Sequence)
            and not isinstance(matrix_raw, (str, bytes))
            and isinstance(times_raw, Sequence)
            and not isinstance(times_raw, (str, bytes))
            and isinstance(labels_raw, Sequence)
            and not isinstance(labels_raw, (str, bytes))
        ):
            self._draw_waveform_message(
                canvas, "N/A", "The waveform payload is incomplete."
            )
            return
        try:
            matrix = [
                [float(value) for value in row]
                for row in matrix_raw
            ]
            times = [float(value) for value in times_raw]
            labels = [str(value).split(" · ", 1)[0] for value in labels_raw]
        except (TypeError, ValueError):
            self._draw_waveform_message(
                canvas, "N/A", "The waveform payload contains invalid values."
            )
            return
        if (
            not matrix
            or len(labels) != len(matrix)
            or len(times) < 2
            or any(len(row) != len(times) for row in matrix)
            or not all(math.isfinite(value) for value in times)
            or any(right <= left for left, right in zip(times, times[1:]))
        ):
            self._draw_waveform_message(
                canvas, "N/A", "The waveform payload has inconsistent dimensions."
            )
            return

        amplitude_limit = max(
            (
                abs(value)
                for row in matrix
                for value in row
                if math.isfinite(value)
            ),
            default=0.0,
        )
        configured_limit = payload.get("amplitude_limit_uv")
        if isinstance(configured_limit, (int, float)) and math.isfinite(
            float(configured_limit)
        ):
            amplitude_limit = max(amplitude_limit, abs(float(configured_limit)))
        amplitude_limit = max(amplitude_limit, 1e-9)
        best_row_raw = payload.get(
            "best_channel_row", payload.get("best_row_index", -1)
        )
        best_row = int(best_row_raw) if isinstance(best_row_raw, int) else -1

        width = max(canvas.winfo_width(), 220)
        height = max(canvas.winfo_height(), 165)
        compact = width < 280
        margin_l = 48 if compact else 58
        margin_r = 54 if compact else 68
        margin_t, margin_b = 16, 42
        grid_w = max(70.0, width - margin_l - margin_r)
        grid_h = max(80.0, height - margin_t - margin_b)
        x0, y0 = float(margin_l), float(margin_t)
        cell_w = grid_w / len(times)
        cell_h = grid_h / len(matrix)
        for row_index, row in enumerate(matrix):
            top = y0 + row_index * cell_h
            for sample_index, value in enumerate(row):
                left = x0 + sample_index * cell_w
                canvas.create_rectangle(
                    left,
                    top,
                    left + cell_w + 0.5,
                    top + cell_h + 0.5,
                    fill=waveform_color(value, amplitude_limit),
                    outline="",
                )
            label_color = "#b42318" if row_index == best_row else "#475467"
            canvas.create_text(
                x0 - 12,
                top + cell_h / 2,
                anchor="e",
                text=("★ " if row_index == best_row else "") + labels[row_index],
                fill=label_color,
                font=("TkFixedFont", 8, "bold" if row_index == best_row else "normal"),
            )
            if row_index == best_row:
                canvas.create_rectangle(
                    x0,
                    top,
                    x0 + grid_w,
                    top + cell_h,
                    outline="#b42318",
                    width=2,
                )
        canvas.create_rectangle(
            x0, y0, x0 + grid_w, y0 + grid_h, outline="#344054", width=1
        )

        time_span = times[-1] - times[0]
        if time_span > 0.0 and times[0] <= 0.0 <= times[-1]:
            zero_x = x0 + (
                (0.0 - times[0]) / time_span
            ) * max(0.0, grid_w - cell_w) + cell_w / 2.0
            canvas.create_line(
                zero_x,
                y0,
                zero_x,
                y0 + grid_h,
                fill="#111827",
                dash=(5, 4),
                width=2,
            )
        tick_values = [times[0], 0.0, times[-1]]
        for value in tick_values:
            if not times[0] <= value <= times[-1]:
                continue
            x = x0 + ((value - times[0]) / time_span) * max(
                0.0, grid_w - cell_w
            ) + cell_w / 2.0
            canvas.create_line(
                x, y0 + grid_h, x, y0 + grid_h + 5, fill="#475467"
            )
            canvas.create_text(
                x,
                y0 + grid_h + 19,
                text=f"{value:g}",
                fill="#475467",
                font=("TkDefaultFont", 8),
            )
        canvas.create_text(
            x0 + grid_w / 2,
            y0 + grid_h + 34,
            text="Time from spike (ms)",
            fill="#475467",
            font=("TkDefaultFont", 8),
        )

        colorbar_gap = 10 if compact else 28
        colorbar_width = 11 if compact else 16
        colorbar_label_gap = 5 if compact else 7
        colorbar_x = x0 + grid_w + colorbar_gap
        colorbar_h = min(120.0, grid_h)
        steps = 80
        for index in range(steps):
            value = amplitude_limit * (1.0 - 2.0 * index / max(1, steps - 1))
            top = y0 + colorbar_h * index / steps
            bottom = y0 + colorbar_h * (index + 1) / steps
            canvas.create_rectangle(
                colorbar_x,
                top,
                colorbar_x + colorbar_width,
                bottom,
                fill=waveform_color(value, amplitude_limit),
                outline="",
            )
        canvas.create_rectangle(
            colorbar_x,
            y0,
            colorbar_x + colorbar_width,
            y0 + colorbar_h,
            outline="#475467",
        )
        for value, top in (
            (amplitude_limit, y0),
            (0.0, y0 + colorbar_h / 2),
            (-amplitude_limit, y0 + colorbar_h),
        ):
            canvas.create_text(
                colorbar_x + colorbar_width + colorbar_label_gap,
                top,
                anchor="w",
                text=f"{value:.3g}",
                fill="#475467",
                font=("TkDefaultFont", 7),
            )
        canvas.create_text(
            colorbar_x,
            y0 - 16,
            anchor="w",
            text="µV",
            fill="#475467",
            font=("TkDefaultFont", 8),
        )
        mode_label = WAVEFORM_CHANNEL_MODE_LABELS.get(
            key[1], key[1]
        )
        sidebar = canvas is self.waveform_canvas
        ptp_label = "PTP" if sidebar else "max PTP"
        max_ptp = payload.get("max_ptp_uv")
        ptp_text = (
            f" · {ptp_label} {float(max_ptp):.3g} µV"
            if isinstance(max_ptp, (int, float))
            and math.isfinite(float(max_ptp))
            else ""
        )
        if sidebar:
            subtitle = f"{len(matrix)} ch{ptp_text}"
        else:
            subtitle = f"{mode_label} · best + {len(matrix) - 1} nearest{ptp_text}"
        subtitle_label.configure(text=subtitle)

    def _draw_unavailable_unit(
        self,
        key: str,
        *,
        canvas: tk.Canvas | None = None,
    ) -> None:
        canvas = self.canvases[key] if canvas is None else canvas
        canvas.delete("all")
        if canvas is self.canvases.get(key):
            self._canvas_layouts.pop(key, None)
        if key == "waveform":
            self._draw_waveform_message(canvas, "Unavailable", "")
            return
        if key == "timeline":
            self._timeline_cells = []
            self._timeline_cells_by_bin = {}
            self._timeline_preview_cache_key = None
            self._timeline_preview_images = {}
        width = max(canvas.winfo_width(), 300)
        height = max(canvas.winfo_height(), 220)
        canvas.configure(scrollregion=(0, 0, width, height))
        unit_id = self._selected_unit_id_value()
        no_spatial_matches = (
            self.spatial_region is not None and not self._unit_navigation_ids()
        )
        filter_status = self._unit_filter_status(unit_id)
        loading_message = self._unit_loading_message()
        canvas.create_text(
            width / 2,
            height / 2 - 14,
            text="Loading…" if loading_message else "N/A",
            fill="#667085",
            font=("TkDefaultFont", 28, "bold"),
        )
        canvas.create_text(
            width / 2,
            height / 2 + 26,
            text=(
                "No units are inside the selected probe region."
                if no_spatial_matches
                else (
                    loading_message or filter_status
                    or f"Cluster {unit_id} is not available in this session."
                )
            ),
            fill="#667085",
            font=("TkDefaultFont", 12),
        )

    def _update_all(self, *, update_optional_views: bool = True) -> None:
        if self._redraw_after is not None:
            self.after_cancel(self._redraw_after)
            self._redraw_after = None
        self._normalize_control_values()
        if update_optional_views:
            self._reconcile_unit_filter_selection()
        self.hover_cell = None
        self._hover_signature = None
        self._hover_tooltip_text = ""
        unit_idx = self._selected_local_unit_index()
        cluster_id = self._selected_unit_id_value()
        if unit_idx is None:
            self.selected_cell = None
            loading_message = self._unit_loading_message()
            self.header_label.configure(text=f"Unit N/A / cluster {cluster_id}")
            no_spatial_matches = (
                self.spatial_region is not None and not self._unit_navigation_ids()
            )
            filter_status = self._unit_filter_status(cluster_id)
            self.status_label.configure(
                text=(
                    "No units match the probe region."
                    if no_spatial_matches
                    else (
                        self._unit_loading_message() or filter_status
                        or f"N/A: cluster {cluster_id} is not available in this session."
                    )
                )
            )
            self.unit_stats_label.configure(
                text=(
                    loading_message or (
                        f"N/A\n{filter_status}"
                        if filter_status
                        else "N/A\nThis unit is available only in another paired window."
                    )
                )
            )
            self.cell_label.configure(text="Loading…" if loading_message else "N/A for this session")
            self._sync_context_controls()
            self._draw_probe_canvas()
            self._draw_active_tab()
            return

        self.header_label.configure(text=f"Unit {unit_idx:03d} / cluster {cluster_id}")
        self.status_label.configure(text="")
        self.unit_stats_label.configure(text="")
        self._update_cell_label()
        self._sync_context_controls()
        if update_optional_views:
            self._draw_probe_canvas()
        self._draw_active_tab(update_optional_views=update_optional_views)

    def _current_matrix(self) -> list[list[float | None]]:
        unit_idx = self._selected_local_unit_index()
        if unit_idx is None:
            return [[None for _x in range(self.data.n_x)] for _y in range(self.data.n_y)]
        start, end = self._source_bins_for_display_range()
        matrix = self.data.response_matrix(
            unit_idx,
            start,
            end,
            self.value_mode_var.get(),
        )
        subtract_range = self._rf_subtraction_range()
        if subtract_range is not None:
            matrix = subtract_response_matrices(
                matrix,
                self.data.response_matrix(unit_idx, *subtract_range, self.value_mode_var.get()),
            )
        return matrix

    def _delay_matrix_for_time_groups(self, floor: float = 0.0) -> list[list[float | None]]:
        delay, _entropy, _x_groups, _y_groups = self._grouped_temporal_metric_matrices(
            floor,
            smooth=False,
        )
        return delay

    def _base_bin_ms(self) -> float:
        edges = self.data.time_bin_edges
        cached = self._base_bin_cache
        if cached is not None and cached[0] is edges:
            return cached[1]
        diffs = [
            (edges[i + 1] - edges[i]) * 1000.0
            for i in range(len(edges) - 1)
        ]
        positive = [diff for diff in diffs if diff > 1e-9]
        base = min(positive) if positive else 1.0
        self._base_bin_cache = (edges, base)
        return base

    def _time_axis_start_ms(self) -> float:
        return self.data.time_bin_edges[0] * 1000.0

    def _time_axis_end_ms(self) -> float:
        return self.data.time_bin_edges[-1] * 1000.0

    def _time_axis_range_ms(self) -> tuple[float, float]:
        return self._time_axis_start_ms(), self._time_axis_end_ms()

    def _total_time_ms(self) -> float:
        start, end = self._time_axis_range_ms()
        return max(end - start, self._base_bin_ms())

    def _time_group_size(self) -> int:
        base = self._base_bin_ms()
        total = self._total_time_ms()
        try:
            requested = float(self.time_res_ms_var.get())
        except (tk.TclError, ValueError):
            requested = base
        requested = max(base, min(total, requested))
        # This is a duration multiplier, not a count of source bins. Unequal
        # bins can make the full time span wider than n_bins * base.
        group_size = max(1, int(round(requested / base)))
        self.time_res_ms_var.set(format_ms(group_size * base))
        return group_size

    def _time_groups(self) -> tuple[AxisGroup, ...]:
        # Loaded axes are immutable for a document's lifetime. Keep the axis
        # object in the key so switching documents cannot reuse stale groups.
        edges = self.data.time_bin_edges
        try:
            requested = self.time_res_ms_var.get()
        except (tk.TclError, ValueError):
            requested = None
        cached = self._time_groups_cache
        if cached is not None and cached[0] is edges and cached[1] == requested:
            return cached[2]
        group_size = self._time_group_size()
        target_duration_ms = group_size * self._base_bin_ms()
        groups = tuple(
            physical_time_groups(
                [edge * 1000.0 for edge in edges],
                target_duration_ms,
            )
        )
        self._time_groups_cache = (edges, self.time_res_ms_var.get(), groups)
        return groups

    def _time_group_count(self) -> int:
        return max(1, len(self._time_groups()))

    def _display_range_indices(self) -> AxisGroup:
        count = self._time_group_count()
        start = max(0, min(count - 1, min(self.range_start_var.get(), self.range_end_var.get())))
        end = max(0, min(count - 1, max(self.range_start_var.get(), self.range_end_var.get())))
        return start, end

    def _is_full_display_range(self) -> bool:
        start, end = self._display_range_indices()
        return start == 0 and end == self._time_group_count() - 1

    def _display_range_label(self) -> str:
        start_ms, end_ms = self._timeline_selected_time_bounds_ms()
        return f"{format_ms(start_ms)} to {format_ms(end_ms)} ms"

    def _selected_time_bounds_ms(self) -> tuple[float, float]:
        """Return the independent spatial RF summation window."""
        start, end = self._source_bins_for_time_controls()
        return (
            self.data.time_bin_edges[start] * 1000.0,
            self.data.time_bin_edges[end + 1] * 1000.0,
        )

    def _timeline_selected_source_bins(self) -> AxisGroup:
        groups = self._time_groups()
        start, end = self._display_range_indices()
        return groups[start][0], groups[end][1]

    def _timeline_selected_time_bounds_ms(self) -> tuple[float, float]:
        start, end = self._timeline_selected_source_bins()
        return (
            self.data.time_bin_edges[start] * 1000.0,
            self.data.time_bin_edges[end + 1] * 1000.0,
        )

    def _time_group_bounds_ms(self, display_bin: int) -> tuple[float, float]:
        groups = self._time_groups()
        idx = max(0, min(len(groups) - 1, int(display_bin)))
        start, end = groups[idx]
        return self.data.time_bin_edges[start] * 1000.0, self.data.time_bin_edges[end + 1] * 1000.0

    def _time_group_label(self, display_bin: int) -> str:
        start_ms, end_ms = self._time_group_bounds_ms(display_bin)
        return f"{format_ms(start_ms)}–{format_ms(end_ms)} ms"

    def _time_group_start_label(self, display_bin: int) -> str:
        start_ms, _end_ms = self._time_group_bounds_ms(display_bin)
        return f"{format_ms(start_ms)} ms"

    def _time_group_center_ms(self, display_bin: int) -> float:
        start_ms, end_ms = self._time_group_bounds_ms(display_bin)
        return (start_ms + end_ms) / 2.0

    def _source_bins_for_display_bin(self, display_bin: int) -> AxisGroup:
        groups = self._time_groups()
        idx = max(0, min(len(groups) - 1, int(display_bin)))
        return groups[idx]

    def _source_bins_for_display_range(self) -> AxisGroup:
        return self._source_bins_for_time_controls()

    def _plot_range_group_indices(self) -> AxisGroup:
        source_start, source_end = self._source_bins_for_time_controls()
        groups = self._time_groups()
        start_group = next(
            (index for index, (start, end) in enumerate(groups) if start <= source_start <= end),
            0,
        )
        end_group = next(
            (index for index, (start, end) in enumerate(groups) if start <= source_end <= end),
            len(groups) - 1,
        )
        return start_group, end_group

    def _time_grouped_hist(self, hist: list[float]) -> list[float]:
        return [float(sum(hist[start : end + 1])) for start, end in self._time_groups()]

    def _has_time_selection(self) -> bool:
        return not self._is_full_display_range()

    def _visible_timeline_bins(self, display_bins: int) -> list[int]:
        # Timeline is an overview: its own selection highlights bins but never
        # removes temporal context. A dedicated timeline filter can be added
        # later if filtering is needed independently of the RF sum controls.
        return list(range(display_bins))

    def _sync_time_control_ranges(self) -> None:
        axis_start, axis_end = self._time_axis_range_ms()
        source_step = self._base_bin_ms()
        for name in ("range_start_spin", "range_end_spin", "subtract_start_spin", "subtract_end_spin"):
            if hasattr(self, name):
                getattr(self, name).configure(from_=axis_start, to=axis_end, increment=source_step)
        if hasattr(self, "time_res_spin"):
            base = self._base_bin_ms()
            self.time_res_spin.configure(from_=base, to=self._total_time_ms(), increment=base)

    def _x_target_bins(self) -> int:
        try:
            value = int(self.x_bins_var.get())
        except (tk.TclError, ValueError):
            value = self.data.n_x
        value = max(1, min(self.data.n_x, value))
        self.x_bins_var.set(value)
        return value

    def _y_target_bins(self) -> int:
        try:
            value = int(self.y_bins_var.get())
        except (tk.TclError, ValueError):
            value = self.data.n_y
        value = max(1, min(self.data.n_y, value))
        self.y_bins_var.set(value)
        return value

    def _smooth_radius(self) -> int:
        try:
            value = int(self.smooth_radius_var.get())
        except (tk.TclError, ValueError):
            value = 0
        value = max(0, min(3, value))
        self.smooth_radius_var.set(value)
        return value

    def _x_groups(self) -> list[AxisGroup]:
        return axis_groups_for_target(self.data.n_x, self._x_target_bins())

    def _display_y_groups(self) -> list[AxisGroup]:
        groups = axis_groups_for_target(self.data.n_y, self._y_target_bins())
        if self.flip_y_var.get():
            groups = list(reversed(groups))
        return groups

    def _prepare_plot_matrix(
        self,
        matrix: list[list[float | None]],
        *,
        smooth: bool = True,
    ) -> tuple[list[list[float | None]], list[AxisGroup], list[AxisGroup]]:
        if isinstance(matrix, PreparedSpatialMatrix):
            return [row[:] for row in matrix], matrix.x_groups, matrix.y_groups
        x_groups = self._x_groups()
        y_groups = self._display_y_groups()
        prepared = reduce_matrix_xy(matrix, y_groups, x_groups)
        if smooth:
            prepared = smooth_matrix(prepared, self._smooth_radius())
        return prepared, x_groups, y_groups

    def _prepare_response_plot_matrix(
        self,
        source_start: int,
        source_end: int,
        *,
        smooth: bool = True,
    ) -> tuple[list[list[float | None]], list[AxisGroup], list[AxisGroup]]:
        """Pool display-cell observations before deriving normalized values."""

        x_groups = self._x_groups()
        y_groups = self._display_y_groups()
        unit_idx = self._selected_local_unit_index()
        if unit_idx is None:
            return [], x_groups, y_groups
        frames = self.data.spatial_group_response_frames(
            unit_idx,
            [(source_start, source_end)],
            self.value_mode_var.get(),
            y_groups,
            x_groups,
            smooth_radius=self._smooth_radius() if smooth else 0,
        )
        return _nullable_array_list(frames[0]), x_groups, y_groups

    def _prepare_rf_plot_matrix(
        self,
    ) -> tuple[list[list[float | None]], list[AxisGroup], list[AxisGroup]]:
        matrix, x_groups, y_groups = self._prepare_response_plot_matrix(
            *self._source_bins_for_time_controls()
        )
        subtract_range = self._rf_subtraction_range()
        if subtract_range is not None:
            baseline, _, _ = self._prepare_response_plot_matrix(*subtract_range)
            matrix = subtract_response_matrices(matrix, baseline)
        return matrix, x_groups, y_groups

    def _grouped_temporal_metric_matrices(
        self,
        floor: float = 0.0,
        *,
        smooth: bool = True,
    ) -> tuple[
        list[list[float | None]],
        list[list[float | None]],
        list[AxisGroup],
        list[AxisGroup],
    ]:
        x_groups = self._x_groups()
        y_groups = self._display_y_groups()
        unit_idx = self._selected_local_unit_index()
        if unit_idx is None:
            return [], [], x_groups, y_groups
        delay, entropy = self.data.spatial_group_temporal_arrays(
            unit_idx,
            y_groups,
            x_groups,
            self._time_groups(),
            smooth_radius=self._smooth_radius() if smooth else 0,
            count_floor=max(0.0, float(floor)),
        )
        return _nullable_array_list(delay), _nullable_array_list(entropy), x_groups, y_groups

    def _group_hist(self, y_start: int, y_end: int, x_start: int, x_end: int) -> list[float]:
        unit_idx = self._selected_local_unit_index()
        if unit_idx is None:
            return [0.0 for _ in range(self.data.n_bins)]
        n = max(
            1,
            self.data.spatial_group_source_pixel_count(
                (y_start, y_end),
                (x_start, x_end),
            ),
        )
        return [
            value / n
            for value in self.data.spatial_group_count_histogram(
                unit_idx,
                (y_start, y_end),
                (x_start, x_end),
            )
        ]

    def _group_response_value(
        self,
        y_start: int,
        y_end: int,
        x_start: int,
        x_end: int,
        source_start: int,
        source_end: int,
    ) -> float | None:
        unit_idx = self._selected_local_unit_index()
        if unit_idx is None:
            return None
        return self.data.spatial_group_response_value(
            unit_idx,
            (y_start, y_end),
            (x_start, x_end),
            source_start,
            source_end,
            self.value_mode_var.get(),
        )

    def _group_response_values(
        self,
        y_start: int,
        y_end: int,
        x_start: int,
        x_end: int,
    ) -> list[float | None]:
        unit_idx = self._selected_local_unit_index()
        if unit_idx is None:
            return [None for _group in self._time_groups()]
        return self.data.spatial_group_response_values(
            unit_idx,
            (y_start, y_end),
            (x_start, x_end),
            self._time_groups(),
            self.value_mode_var.get(),
        )

    def _y_group_text(self, y_start: int, y_end: int) -> str:
        if y_start == y_end:
            return f"yIdx {y_start + 1}; y {format_pos(self.data.y_positions[y_start])}"
        return (
            f"yIdx {y_start + 1}-{y_end + 1}; "
            f"y {format_pos(self.data.y_positions[y_start])}..{format_pos(self.data.y_positions[y_end])}"
        )

    def _x_group_text(self, x_start: int, x_end: int) -> str:
        if x_start == x_end:
            return f"xIdx {x_start + 1}; x {format_pos(self.data.x_positions[x_start])}"
        return (
            f"xIdx {x_start + 1}-{x_end + 1}; "
            f"x {format_pos(self.data.x_positions[x_start])}..{format_pos(self.data.x_positions[x_end])}"
        )

    def _current_matrix_label(self) -> str:
        start_ms, end_ms = self._selected_time_bounds_ms()
        if self._rf_subtraction_range() is not None:
            return f"{self.value_mode_var.get()}: {self._rf_window_expression()}"
        return f"{self.value_mode_var.get()}: {format_ms(start_ms)} to {format_ms(end_ms)} ms"

    def _rf_window_expression(self) -> str:
        start_ms, end_ms = self._selected_time_bounds_ms()
        first = f"{format_ms(start_ms)} ms – {format_ms(end_ms)} ms"
        subtract_range = self._rf_subtraction_range()
        if subtract_range is None:
            return first
        start, end = subtract_range
        second = (
            f"{format_ms(self.data.time_bin_edges[start] * 1000.0)} ms – "
            f"{format_ms(self.data.time_bin_edges[end + 1] * 1000.0)} ms"
        )
        return f"({first}) − ({second})"

    def _rf_sum_range_value_text(self, value: float | None) -> str:
        value_mode = self.value_mode_var.get()
        start_ms, end_ms = self._selected_time_bounds_ms()
        if self._rf_subtraction_range() is not None:
            value_text = "NaN" if value is None else format_response_value(value, value_mode)
            return (
                f"RF A − B {self._rf_window_expression()}: "
                f"{value_text} {value_mode_unit(value_mode)}"
            )
        return (
            f"RF sum range {format_ms(start_ms)}–{format_ms(end_ms)} ms: "
            f"{format_response_value(value, value_mode)} {value_mode_unit(value_mode)}"
        )

    def _cell_metrics_text(
        self,
        y_start: int,
        y_end: int,
        x_idx: int,
        x_end: int,
        display_bin: int | None = None,
    ) -> str:
        unit_info, spike_time = self._cell_inspector_texts(
            y_start,
            y_end,
            x_idx,
            x_end,
            display_bin,
        )
        return f"{unit_info}\n{spike_time}"

    def _displayed_cell_readout(self, cell):
        y_start, _, x_start, _ = cell
        unit = self.unit_idx.get()
        mode = self.value_mode_var.get()
        time_groups = self._time_groups()
        x_groups, y_groups = self._x_groups(), self._display_y_groups()
        col = next(i for i, (a, b) in enumerate(x_groups) if a <= x_start <= b)
        row = next(i for i, (a, b) in enumerate(y_groups) if a <= y_start <= b)
        yg, xg = y_groups[row], x_groups[col]
        current_range = self._source_bins_for_time_controls()
        subtract = self._rf_subtraction_range()
        full_range = (0, self.data.n_bins - 1)
        ranges = [current_range, full_range, *([subtract] if subtract is not None else []), *time_groups]
        radius = self._smooth_radius()
        if radius:
            # After r smoothing passes only r adjacent displayed bins can
            # influence this pixel. Pool and smooth that same neighbourhood.
            first_row, first_col = max(0, row - radius), max(0, col - radius)
            ys = y_groups[first_row:row + radius + 1]
            xs = x_groups[first_col:col + radius + 1]
            iy, ix = row - first_row, col - first_col
            frames = self.data.spatial_group_response_frames(unit, ranges, mode, ys, xs, smooth_radius=radius)
            values = [float(v) if math.isfinite(v) else None for v in frames[:, iy, ix]]
            delay_map, entropy_map = self.data.spatial_group_temporal_arrays(
                unit, y_groups, x_groups, time_groups, smooth_radius=radius,
            )
            delay = float(delay_map[row, col]) if math.isfinite(delay_map[row, col]) else None
            peak_bin = self._time_group_index_for_ms(delay) if delay is not None else None
            entropy = float(entropy_map[row, col])
        else:
            values = self.data.spatial_group_response_values(unit, yg, xg, ranges, mode)
            metrics = self.data.spatial_group_temporal_metrics(unit, yg, xg, time_groups)
            peak_bin, delay, entropy = metrics.peak_group_index, metrics.delay_ms, metrics.entropy
        response = values[0]
        if subtract is not None:
            response = subtract_response_matrices([[response]], [[values[2]]])[0][0]
        return (*yg, *xg), values[-len(time_groups):], response, values[1], (peak_bin, delay, entropy)

    def _cell_inspector_texts(
        self,
        y_start: int,
        y_end: int,
        x_idx: int,
        x_end: int,
        display_bin: int | None = None,
    ) -> tuple[str, str]:
        unit_idx = self.unit_idx.get()
        value_mode = self.value_mode_var.get()
        unit = value_mode_unit(value_mode)
        (y_start, y_end, x_idx, x_end), display_values, range_value, total_value, temporal = (
            self._displayed_cell_readout((y_start, y_end, x_idx, x_end))
        )
        bin_idx = self.bin_var.get() if display_bin is None else int(display_bin)
        bin_idx = max(0, min(len(display_values) - 1, bin_idx))
        peak_bin, delay, ent = temporal
        peak_value = display_values[peak_bin] if peak_bin is not None else None
        delay_text = f"{delay:.1f} ms" if delay is not None else "n/a"
        peak_text = f"{peak_bin + 1} ({self._time_group_label(peak_bin)})" if peak_bin is not None else "n/a"
        group_note = (
            (("mean" if value_mode == VALUE_MODE_COUNT else "presentation-weighted")
             + " over source pixels")
            if (x_end != x_idx or y_end != y_start)
            else ""
        )
        unit_info = (
            f"cluster {self.data.cluster_id(unit_idx)}\n"
            f"{self._y_group_text(y_start, y_end)}, {self._x_group_text(x_idx, x_end)}"
        )
        if group_note:
            unit_info += f"\n{group_note}"
        spike_time = (
            f"bin {format_response_value(display_values[bin_idx], value_mode)} {unit} "
            f"({self._time_group_label(bin_idx)})\n"
            f"{self._rf_sum_range_value_text(range_value)}\n"
            f"full window {format_response_value(total_value, value_mode)} {unit}\n"
            f"peak {format_response_value(peak_value, value_mode)} {unit}\n"
            f"peak bin {peak_text}\n"
            f"count-rate peak delay {delay_text}, count entropy {ent:.3f}"
        )
        return unit_info, spike_time

    def _update_cell_label(
        self,
        cell: CellRef | None = None,
        prefix: str = "",
        display_bin: int | None = None,
    ) -> None:
        if self._selected_local_unit_index() is None:
            self.cell_label.configure(text="N/A for this session")
            return
        if cell is None and self.hover_cell is not None:
            cell = self.hover_cell
            prefix = "Hover\n"
        if cell is None and self.selected_cell is None:
            best_y, best_x = self.data.best_cell(self.unit_idx.get())
            self.selected_cell = (best_y, best_y, best_x, best_x)
        if cell is None:
            cell = self.selected_cell
        if cell is None:
            return
        y_start, y_end, x_idx, x_end = cell
        unit_info, spike_time = self._cell_inspector_texts(
            y_start,
            y_end,
            x_idx,
            x_end,
            display_bin,
        )
        self.cell_label.configure(
            text=prefix + spike_time
        )
        self.unit_stats_label.configure(text=prefix + unit_info)

    def _cell_tooltip_text(self, cell: CellRef, display_bin: int | None = None) -> str:
        y_start, y_end, x_start, x_end = cell
        if self._active_tab_key() == "results":
            pane = self.results_pane
            overlay = pane.cache.get(self._selected_unit_id_value(), mode=pane.dimension.get(), rf_type=pane.rf_type.get())
            lines = [self._y_group_text(y_start, y_end), self._x_group_text(x_start, x_end)]
            if overlay.available:
                flags = overlay.flags[y_start:y_end + 1, x_start:x_end + 1]
                for bit, label in ((1, "2D"), (2, "1D")):
                    if pane.dimension.get() in {label, "Both"}:
                        lines.append(f"{label}: {int(((flags & bit) != 0).sum())} detected source bins")
            if overlay.unavailable:
                lines.append(" / ".join(overlay.unavailable) + " unavailable")
            return "\n".join(lines)
        value_mode = self.value_mode_var.get()
        unit = value_mode_unit(value_mode)
        (y_start, y_end, x_start, x_end), display_values, plot_value, total, temporal = self._displayed_cell_readout(cell)
        bin_idx = self.bin_var.get() if display_bin is None else int(display_bin)
        bin_idx = max(0, min(len(display_values) - 1, bin_idx))
        _, delay, _ = temporal
        return "\n".join(
            [
                self._y_group_text(y_start, y_end),
                self._x_group_text(x_start, x_end),
                f"bin {bin_idx + 1}: {format_response_value(display_values[bin_idx], value_mode)} {unit}",
                self._rf_sum_range_value_text(plot_value),
                f"full window: {format_response_value(total, value_mode)} {unit}",
                f"delay {delay:.1f} ms" if delay is not None else "delay n/a",
            ]
        )

    def _draw_rf(self) -> None:
        if self._active_tab_key() == "results":
            x_groups, y_groups = self._x_groups(), self._display_y_groups()
            prepared = ([[1.0] * len(x_groups) for _ in y_groups], x_groups, y_groups)
        else:
            prepared = self._prepare_rf_plot_matrix()
        matrix = PreparedSpatialMatrix(*prepared)
        title = f"RF map - {self._current_matrix_label()}"
        if self.polar_layout_var.get():
            self._draw_polar_matrix(
                "rf",
                matrix,
                title,
                self.palette_var.get(),
                value_suffix=value_mode_suffix(self.value_mode_var.get()),
                fixed_range=None,
            )
        else:
            self._draw_heatmap(
                "rf",
                matrix,
                title,
                self.palette_var.get(),
                value_suffix=value_mode_suffix(self.value_mode_var.get()),
                fixed_range=None,
            )

    def _draw_delay(self) -> None:
        delay, _entropy, x_groups, y_groups = self._grouped_temporal_metric_matrices(0.0)
        delay_matrix = PreparedSpatialMatrix(delay, x_groups, y_groups)
        if self.polar_layout_var.get():
            self._draw_polar_matrix(
                "delay",
                delay_matrix,
                "Peak response delay",
                "Delay",
                value_suffix=" ms",
                fixed_range=self._time_axis_range_ms(),
            )
        else:
            self._draw_heatmap(
                "delay",
                delay_matrix,
                "Peak response delay",
                "Delay",
                value_suffix=" ms",
                fixed_range=self._time_axis_range_ms(),
            )

    def _draw_heatmap(
        self,
        key: str,
        matrix: list[list[float | None]],
        title: str,
        palette: str,
        value_suffix: str,
        fixed_range: tuple[float, float] | None,
    ) -> None:
        canvas = self.canvases[key]
        canvas.delete("all")
        result_only = key == "rf" and self._active_tab_key() == "results"
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        margin_l, margin_r, margin_t, margin_b = 78, 128, (22 if key == "rf" else 56), 72
        plot_w = max(10, w - margin_l - margin_r)
        plot_h = max(10, h - margin_t - margin_b)
        disp, x_groups, y_groups = self._prepare_plot_matrix(matrix)
        n_cols = len(x_groups)
        n_rows = len(y_groups)
        cell_x, cell_y, grid_w, grid_h = spatial_grid_dimensions(
            plot_w,
            plot_h,
            n_cols,
            n_rows,
            minimum_cell_width=4.0,
        )
        x0 = margin_l + (plot_w - grid_w) / 2
        y0 = margin_t + (plot_h - grid_h) / 2
        if fixed_range is None:
            low, high = palette_response_range(disp, palette)
        else:
            low, high = fixed_range

        if key == "rf" and hasattr(self, "rf_map_subtitle_label"):
            summary = title.removeprefix("RF map - ").removeprefix("RF map – ")
            self.rf_map_subtitle_label.configure(text=summary)
        else:
            canvas.create_text(
                20,
                22,
                anchor="w",
                text=title,
                font=("TkDefaultFont", 13, "bold"),
                fill="#1d1d1f",
            )
        for display_y, row in enumerate(disp):
            y = y0 + display_y * cell_y
            for x_idx, value in enumerate(row):
                x = x0 + x_idx * cell_x
                if result_only:
                    fill = "#ffffff"
                elif palette == "Delay":
                    fill = delay_color(value, low, high)
                else:
                    fill = palette_color(value, low, high, palette)
                canvas.create_rectangle(
                    x,
                    y,
                    x + cell_x,
                    y + cell_y,
                    fill=fill,
                    outline="#ffffff",
                    width=0,
                )
                if (value is None or not math.isfinite(float(value))) and not (
                    key == "rf" and self.rf_subtract_var.get()
                ):
                    self._draw_missing_hatch(canvas, x, y, x + cell_x, y + cell_y)

        self._canvas_layouts[key] = {
            "geometry": "rectangle", "x0": x0, "y0": y0,
            "cell": cell_x, "cell_y": cell_y, "grid_w": grid_w, "grid_h": grid_h,
            "x_groups": x_groups, "y_groups": y_groups,
        }
        self._draw_axes(canvas, x0, y0, cell_x, cell_y, grid_w, grid_h, x_groups, y_groups)
        if key == "rf":
            self._draw_rf_overlays(result_only=result_only)
        self._draw_selection_outline(
            canvas,
            x0,
            y0,
            cell_x,
            cell_y,
            x_groups,
            y_groups,
        )
        if not result_only:
            self._draw_colorbar(canvas, x0 + grid_w + 36, y0, min(220, grid_h), low, high, palette, value_suffix,
                                show_missing=any(value is None or not math.isfinite(float(value)) for row in disp for value in row))

    def _draw_rf_overlays(self, *, result_only: bool) -> None:
        self._draw_saved_rf_overlay(result_only=result_only)
        if not result_only and self._rf_detection_overlay is not None:
            self._draw_detection_overlay()

    def _draw_saved_rf_overlay(self, *, result_only: bool) -> None:
        pane = self.results_pane
        pane.unit_id = self._selected_unit_id_value()
        if result_only:
            selections = [(pane.dimension.get(), pane.rf_type.get())]
            pane.update_details()
        else:
            layers = self._shown_rf_overlay_layers()
            if not self.settings.rf_result_overlay_enabled or not layers:
                return
            selections = []
            for polarity in ("excitatory", "inhibitory"):
                dimensions = [dimension for dimension in ("2d", "1d") if f"{polarity}_{dimension}" in layers]
                if dimensions:
                    selections.append(("Both" if len(dimensions) == 2 else dimensions[0].upper(), polarity))
            pane.update_details(layers=layers)
        if not self.inspector_window.winfo_viewable():
            self.inspector_window.set_results(pane.details.get())
        if not result_only and pane.status.get():
            self.rf_map_subtitle_label.configure(
                text=f"{self._current_matrix_label()} · {pane.status.get()}"
            )
        legend_y = 12
        for mode, polarity in selections:
            if self._draw_saved_rf_polarity(mode, polarity, result_only=result_only, legend_y=legend_y):
                legend_y += 20

    def _draw_saved_rf_polarity(self, mode, polarity, *, result_only, legend_y) -> bool:
        pane = self.results_pane
        unit_id = self._selected_unit_id_value()
        overlay = pane.cache.get(unit_id, mode=mode, rf_type=polarity)
        canvas = self.canvases["rf"]
        if not overlay.available:
            return False
        layout = self._canvas_layouts["rf"]
        if polarity == "excitatory":
            colors = {1: self.settings.rf_result_overlay_2d_color,
                      2: self.settings.rf_result_overlay_1d_color,
                      3: self.settings.rf_result_overlay_overlap_color}
        else:
            colors = {1: self.settings.rf_result_overlay_inhibitory_2d_color,
                      2: self.settings.rf_result_overlay_inhibitory_1d_color,
                      3: self.settings.rf_result_overlay_inhibitory_overlap_color}
        filled = result_only and self.settings.rf_result_overlay_style == "Individual bins"
        dash = (5, 3) if polarity == "inhibitory" and not filled else ()
        border = self.settings.rf_result_overlay_width
        drawn_flags = self._draw_native_rf_flags(
            layout, overlay.flags, colors, fill=filled, dash=dash,
            width=border, prefix="rf-result", layer=f"rf-polarity-{polarity}",
        )
        if result_only:
            self._draw_saved_rf_centers(layout, mode, polarity, unit_id)
        x = 20
        for flag, label in ((1, "2D"), (2, "1D"), (3, "Overlap")):
            if flag not in drawn_flags:
                continue
            canvas.create_rectangle(x, legend_y - 6, x + 11, legend_y + 5, outline=colors[flag], width=border, dash=dash,
                                    fill=colors[flag] if filled else "", tags="rf-result-legend")
            canvas.create_text(x + 17, legend_y, anchor="w", text=f"{polarity.title()} {label}", fill="#475467", tags="rf-result-legend")
            x += 148
        return bool(drawn_flags)

    def _draw_detection_overlay(self):
        selection, flags, centers = self._rf_detection_overlay
        try:
            selected = self.workspace_document.rf_selection()
        except ValueError:
            return
        if selection != selected:
            return
        layout = self._canvas_layouts["rf"]
        self._draw_native_rf_flags(layout, flags, {1: "#007f83", 2: "#853bb3"}, fill=False, dash=(),
                                   width=3, prefix="rf-detection", layer="rf-detection-bins")
        canvas = self.canvases["rf"]
        for y, x in centers:
            cx, cy = self._saved_bin_center(layout, y, x)
            canvas.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, outline="#ffffff", fill="#24323d", tags="rf-detection-center")

    def _draw_native_rf_flags(self, layout, flags, colors, *, fill, dash, width, prefix, layer) -> set[int]:
        canvas = self.canvases["rf"]
        if self.settings.rf_result_overlay_style == "Region outlines":
            flip_y = self.flip_y_var.get()
            return draw_rf_contours(
                canvas, layout, flags, colors, flip_y=flip_y,
                radial_ascending=self.polar_radius_var.get() == POLAR_RADIUS_MODES[0] or flip_y,
                angular_edges=self.data.spatial_axes.angular_edges, dash=dash, width=width, prefix=prefix, layer=layer,
            )
        x_groups, y_groups = layout["x_groups"], layout["y_groups"]
        drawn_flags = set()
        # Subdivide grouped display cells: a saved native bin keeps its mask
        # and only a true native intersection receives the overlap color.
        for display_y, (ys, ye) in enumerate(y_groups):
            for display_x, (xs, xe) in enumerate(x_groups):
                for source_y in range(ys, ye + 1):
                    for source_x in range(xs, xe + 1):
                        flag = int(flags[source_y, source_x])
                        if not flag:
                            continue
                        color = colors[flag]
                        options = dict(fill=color if fill else "", outline=color, width=width, dash=dash,
                                       tags=(f"{prefix}-overlay", f"{prefix}-{flag}", layer, f"rf-source-{source_y}-{source_x}"))
                        fx = (source_x - xs) / (xe - xs + 1)
                        dx = 1 / (xe - xs + 1)
                        if layout["geometry"] == "rectangle":
                            row = ye - source_y if self.flip_y_var.get() else source_y - ys
                            fy = row / (ye - ys + 1)
                            x = layout["x0"] + (display_x + fx) * layout["cell"]
                            y = layout["y0"] + (display_y + fy) * layout["cell_y"]
                            canvas.create_rectangle(x, y, x + dx * layout["cell"],
                                                    y + layout["cell_y"] / (ye - ys + 1), **options)
                        else:
                            ring = layout["ring_rows"].index(display_y)
                            ascending = self.polar_radius_var.get() == POLAR_RADIUS_MODES[0] or self.flip_y_var.get()
                            row = source_y - ys if ascending else ye - source_y
                            inner = INNER_BLANK_ROWS + (ring + row / (ye - ys + 1)) * layout["ring_span"]
                            outer = inner + layout["ring_span"] / (ye - ys + 1)
                            theta0 = math.radians(90 - self.data.spatial_axes.angular_edges[source_x])
                            theta1 = math.radians(90 - self.data.spatial_axes.angular_edges[source_x + 1])
                            points = self._polar_cell_points(layout["cx"], layout["cy"], layout["scale"], inner, outer, theta0, theta1)
                            canvas.create_polygon(points, **options)
                        drawn_flags.add(flag)
        return drawn_flags

    def _saved_bin_center(self, layout, source_y, source_x):
        column, (xs, xe) = next((index, group) for index, group in enumerate(layout["x_groups"])
                                if group[0] <= source_x <= group[1])
        row, (ys, ye) = next((index, group) for index, group in enumerate(layout["y_groups"])
                             if group[0] <= source_y <= group[1])
        x_fraction = (source_x - xs + .5) / (xe - xs + 1)
        if layout["geometry"] == "rectangle":
            offset = ye - source_y if self.flip_y_var.get() else source_y - ys
            return (layout["x0"] + (column + x_fraction) * layout["cell"],
                    layout["y0"] + (row + (offset + .5) / (ye - ys + 1)) * layout["cell_y"])
        ascending = self.polar_radius_var.get() == POLAR_RADIUS_MODES[0] or self.flip_y_var.get()
        offset = source_y - ys if ascending else ye - source_y
        radius = (INNER_BLANK_ROWS + (layout["ring_rows"].index(row) + (offset + .5) / (ye - ys + 1)) * layout["ring_span"]) * layout["scale"]
        edges = self.data.spatial_axes.angular_edges
        theta = math.radians(90 - (edges[source_x] + edges[source_x + 1]) / 2)
        return layout["cx"] + radius * math.cos(theta), layout["cy"] - radius * math.sin(theta)

    def _draw_saved_rf_centers(self, layout, mode, polarity, unit_id):
        canvas = self.canvases["rf"]
        for dimension in (("2d", "1d") if mode == "Both" else (mode.lower(),)):
            result = self.results_pane.cache.result(dimension, polarity)
            saved = result.for_unit(unit_id) if result is not None else None
            if saved is None:
                continue
            center = saved[1]
            if dimension == "2d":
                for source_y, source_x in zip(*center.nonzero()):
                    x, y = self._saved_bin_center(layout, source_y, source_x)
                    for color, width in (("white", 4), ("#1d1d1f", 2)):
                        canvas.create_line(x - 4, y - 4, x + 4, y + 4, fill=color, width=width, tags="rf-center-2d")
                        canvas.create_line(x - 4, y + 4, x + 4, y - 4, fill=color, width=width, tags="rf-center-2d")
            else:
                for index in center.nonzero()[0]:
                    x, y = self._saved_bin_center(layout, 0 if result.axis == "x" else index,
                                                  index if result.axis == "x" else 0)
                    # A 1-D center is marked at the axis edge, not repeated as
                    # a fictitious point center in every broadcast mask cell.
                    if layout["geometry"] == "rectangle":
                        if result.axis == "x":
                            y = layout["y0"] + layout["grid_h"] + 7
                        else:
                            x = layout["x0"] - 7
                    else:
                        radius = math.hypot(x - layout["cx"], y - layout["cy"])
                        theta = math.atan2(layout["cy"] - y, x - layout["cx"])
                        if result.axis == "x":
                            radius = (INNER_BLANK_ROWS + len(layout["y_groups"]) * layout["ring_span"]) * layout["scale"] + 7
                        else:
                            theta = math.radians(90 - layout["angular_edges_deg"][0])
                        x, y = layout["cx"] + radius * math.cos(theta), layout["cy"] - radius * math.sin(theta)
                    canvas.create_polygon(x, y - 4, x - 4, y + 3, x + 4, y + 3,
                                          fill="white", outline="#1d1d1f", width=2, tags="rf-center-1d")

    @staticmethod
    def _draw_missing_hatch(
        canvas: tk.Canvas,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
    ) -> None:
        """Overlay clipped diagonal hatching so missing is not read as zero."""

        diagonal = x0 + y0
        diagonal_end = x1 + y1
        while diagonal <= diagonal_end + 1e-9:
            candidates: list[tuple[float, float]] = []
            for x, y in (
                (x0, diagonal - x0),
                (x1, diagonal - x1),
                (diagonal - y0, y0),
                (diagonal - y1, y1),
            ):
                if x0 - 1e-9 <= x <= x1 + 1e-9 and y0 - 1e-9 <= y <= y1 + 1e-9:
                    point = (x, y)
                    if point not in candidates:
                        candidates.append(point)
            if len(candidates) >= 2:
                canvas.create_line(
                    *candidates[0],
                    *candidates[-1],
                    fill="#a9abb1",
                    width=1,
                )
            diagonal += 7.0

    def _draw_axes(
        self,
        canvas: tk.Canvas,
        x0: float,
        y0: float,
        cell_x: float,
        cell_y: float,
        grid_w: float,
        grid_h: float,
        x_groups: list[AxisGroup],
        y_groups: list[AxisGroup],
    ) -> None:
        axis_color = "#475467"
        canvas.create_rectangle(x0, y0, x0 + grid_w, y0 + grid_h, outline="#1f2937", width=1)
        tick_step = max(1, len(x_groups) // 6)
        for group_idx in range(0, len(x_groups), tick_step):
            start, end = x_groups[group_idx]
            x = x0 + (group_idx + 0.5) * cell_x
            canvas.create_line(x, y0 + grid_h, x, y0 + grid_h + 5, fill=axis_color)
            pos = (self.data.x_positions[start] + self.data.x_positions[end]) / 2.0
            canvas.create_text(x, y0 + grid_h + 18, text=format_pos(pos), fill=axis_color, font=("TkDefaultFont", 10))
        if (len(x_groups) - 1) not in range(0, len(x_groups), tick_step):
            start, end = x_groups[-1]
            x = x0 + (len(x_groups) - 0.5) * cell_x
            pos = (self.data.x_positions[start] + self.data.x_positions[end]) / 2.0
            canvas.create_text(x, y0 + grid_h + 18, text=format_pos(pos), fill=axis_color, font=("TkDefaultFont", 10))

        for display_y, (y_start, y_end) in enumerate(y_groups):
            y = y0 + (display_y + 0.5) * cell_y
            canvas.create_line(x0 - 5, y, x0, y, fill=axis_color)
            pos = (self.data.y_positions[y_start] + self.data.y_positions[y_end]) / 2.0
            label = f"{y_start + 1} / {format_pos(pos)}" if y_start == y_end else f"{y_start + 1}-{y_end + 1} / {format_pos(pos)}"
            canvas.create_text(x0 - 10, y, anchor="e", text=label, fill=axis_color, font=("TkDefaultFont", 10))

        canvas.create_text(x0 + grid_w / 2, y0 + grid_h + 44, text="x position", fill=axis_color)
        canvas.create_text(x0 - 58, y0 + grid_h / 2, text="yIdx / y", angle=90, fill=axis_color)

    def _draw_colorbar(
        self,
        canvas: tk.Canvas,
        x: float,
        y: float,
        height: float,
        low: float,
        high: float,
        palette: str,
        suffix: str,
        *,
        show_missing: bool = True,
    ) -> None:
        steps = 90
        width = 16
        unit_title = suffix.strip() or "Value"
        canvas.create_text(
            x,
            y - 17,
            anchor="w",
            text=unit_title,
            fill="#6e6e73",
            font=("TkDefaultFont", 10),
        )
        for i in range(steps):
            t0 = i / steps
            value = high - (high - low) * t0
            fill = delay_color(value, low, high) if palette == "Delay" else palette_color(value, low, high, palette)
            y1 = y + height * i / steps
            y2 = y + height * (i + 1) / steps
            canvas.create_rectangle(x, y1, x + width, y2, outline="", fill=fill)
        canvas.create_rectangle(x, y, x + width, y + height, outline="#475467")
        canvas.create_text(
            x + width + 8,
            y,
            anchor="w",
            text=f"{high:.3g}",
            fill="#475467",
            font=("TkDefaultFont", 10),
        )
        canvas.create_text(
            x + width + 8,
            y + height,
            anchor="w",
            text=f"{low:.3g}",
            fill="#475467",
            font=("TkDefaultFont", 10),
        )

        if not show_missing:
            return
        legend_y = y + height + 17
        canvas.create_rectangle(
            x,
            legend_y,
            x + 13,
            legend_y + 13,
            fill="#e6e8eb",
            outline="#c4c6ca",
        )
        difference = canvas is self.canvases.get("rf") and self.rf_subtract_var.get()
        if not difference:
            self._draw_missing_hatch(canvas, x, legend_y, x + 13, legend_y + 13)
        if difference:
            missing_label = "NaN"
        elif palette == "Delay":
            missing_label = "No detected peak"
        else:
            missing_label = "No occupancy"
        canvas.create_text(
            x + 20,
            legend_y + 6.5,
            anchor="w",
            text=missing_label,
            fill="#6e6e73",
            font=("TkDefaultFont", 10),
        )

    def _draw_selection_outline(
        self,
        canvas: tk.Canvas,
        x0: float,
        y0: float,
        cell_x: float,
        cell_y: float,
        x_groups: list[AxisGroup] | None = None,
        y_groups: list[AxisGroup] | None = None,
    ) -> None:
        if self.selected_cell is None:
            return
        y_start, _y_end, x_idx, _x_end = self.selected_cell
        x_groups = x_groups or self._x_groups()
        y_groups = y_groups or self._display_y_groups()
        group_idx = 0
        for idx, (start, end) in enumerate(x_groups):
            if start <= x_idx <= end:
                group_idx = idx
                break
        display_y = None
        for idx, (start, end) in enumerate(y_groups):
            if start <= y_start <= end:
                display_y = idx
                break
        if display_y is None:
            return
        x = x0 + group_idx * cell_x
        y = y0 + display_y * cell_y
        canvas.create_rectangle(
            x + 1,
            y + 1,
            x + cell_x - 1,
            y + cell_y - 1,
            outline="#111827",
            width=2,
        )
        canvas.create_rectangle(
            x + 3,
            y + 3,
            x + cell_x - 3,
            y + cell_y - 3,
            outline="#ffffff",
            width=1,
        )

    def _draw_polar_matrix(
        self,
        key: str,
        matrix: list[list[float | None]],
        title: str,
        palette: str,
        value_suffix: str,
        fixed_range: tuple[float, float] | None,
    ) -> None:
        canvas = self.canvases[key]
        canvas.delete("all")
        result_only = key == "rf" and self._active_tab_key() == "results"
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        disp, x_groups, y_groups = self._prepare_plot_matrix(matrix)
        low, high = (
            fixed_range
            if fixed_range is not None
            else palette_response_range(disp, palette)
        )
        angular_edges = self.data.spatial_axes.grouped_edges(x_groups)
        if not angular_edges:
            self._canvas_layouts.pop(key, None)
            canvas.create_text(w / 2, h / 2, text="Polar view needs angular coordinates", fill="#475467")
            return
        total_deg = abs(angular_edges[-1] - angular_edges[0])
        n_rows = len(y_groups)
        ring_span = polar_ring_span(n_rows)
        radius_units = INNER_BLANK_ROWS + n_rows * ring_span + POLAR_PAD_ROWS
        reserved_height = 84 if key == "rf" else 130
        scale = min((w - 180) / (2 * radius_units), (h - reserved_height) / (2 * radius_units))
        scale = max(4.0, scale)
        cx = w / 2
        cy = h / 2 + (0 if key == "rf" else 22)

        polar_summary = (
            f"{title.removeprefix('RF map - ')} · polar {total_deg:.0f}° · "
            f"radius {self.polar_radius_var.get()}"
        )
        if key == "rf" and hasattr(self, "rf_map_subtitle_label"):
            self.rf_map_subtitle_label.configure(text=polar_summary)
        else:
            canvas.create_text(
                20,
                22,
                anchor="w",
                text=title,
                font=("TkDefaultFont", 13, "bold"),
                fill="#1d1d1f",
            )
            canvas.create_text(
                20,
                44,
                anchor="w",
                text=(
                    f"Polar layout · total angle {total_deg:.0f}° · "
                    f"radius {self.polar_radius_var.get()}"
                ),
                fill="#6e6e73",
            )
        canvas.create_oval(
            cx - INNER_BLANK_ROWS * scale,
            cy - INNER_BLANK_ROWS * scale,
            cx + INNER_BLANK_ROWS * scale,
            cy + INNER_BLANK_ROWS * scale,
            fill="#f8fafc",
            outline="#e5e7eb",
        )

        theta_edges = [math.radians(90 - angle) for angle in angular_edges]
        if self.polar_radius_var.get() == POLAR_RADIUS_MODES[0]:
            ring_rows = sorted(range(n_rows), key=lambda idx: y_groups[idx][0])
        else:
            ring_rows = list(range(n_rows - 1, -1, -1))

        for ring_idx, display_row in enumerate(ring_rows):
            r_inner = INNER_BLANK_ROWS + ring_idx * ring_span
            r_outer = r_inner + ring_span
            for col in range(len(x_groups)):
                value = disp[display_row][col]
                fill = ("#ffffff" if result_only else
                        delay_color(value, low, high) if palette == "Delay" else palette_color(value, low, high, palette))
                points = self._polar_cell_points(cx, cy, scale, r_inner, r_outer, theta_edges[col], theta_edges[col + 1])
                missing = value is None or not math.isfinite(float(value))
                hatch_missing = missing and not (key == "rf" and self.rf_subtract_var.get())
                canvas.create_polygon(
                    points,
                    fill=fill,
                    outline="#c4c6ca" if hatch_missing else "",
                    stipple="gray25" if hatch_missing else "",
                )

        self._canvas_layouts[key] = {
            "geometry": "polar", "cx": cx, "cy": cy, "scale": scale,
            "angular_edges_deg": angular_edges, "x_groups": x_groups, "y_groups": y_groups,
            "ring_rows": ring_rows, "ring_span": ring_span,
        }
        outer_r = (INNER_BLANK_ROWS + n_rows * ring_span) * scale
        canvas.create_oval(cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r, outline="#475467")
        if key == "rf":
            self._draw_rf_overlays(result_only=result_only)
        self._draw_polar_selection_outline(
            canvas,
            cx,
            cy,
            scale,
            theta_edges,
            x_groups,
            y_groups,
            ring_rows,
            ring_span,
        )

        canvas.create_text(cx, cy - outer_r - 18, text="x columns span visual angle", fill="#475467")
        canvas.create_text(
            cx,
            cy + outer_r + 22,
            text=("Saved detection" if result_only else
                  self.value_mode_var.get() if palette != "Delay" else "Delay (ms)"),
            fill="#475467",
        )
        if not result_only:
            self._draw_colorbar(canvas, w - 124, cy - min(220, 2 * outer_r) / 2,
                                min(220, 2 * outer_r), low, high, palette, value_suffix,
                                show_missing=any(value is None or not math.isfinite(float(value)) for row in disp for value in row))

    def _draw_polar_selection_outline(
        self,
        canvas: tk.Canvas,
        cx: float,
        cy: float,
        scale: float,
        theta_edges: list[float],
        x_groups: list[AxisGroup],
        y_groups: list[AxisGroup],
        ring_rows: list[int],
        ring_span: float,
    ) -> None:
        if self.selected_cell is None:
            return
        y_start, _y_end, x_start, _x_end = self.selected_cell
        display_row = next(
            (index for index, (start, end) in enumerate(y_groups) if start <= y_start <= end),
            None,
        )
        column = next(
            (index for index, (start, end) in enumerate(x_groups) if start <= x_start <= end),
            None,
        )
        if display_row is None or column is None or display_row not in ring_rows:
            return
        ring_idx = ring_rows.index(display_row)
        points = self._polar_cell_points(
            cx,
            cy,
            scale,
            INNER_BLANK_ROWS + ring_idx * ring_span,
            INNER_BLANK_ROWS + (ring_idx + 1) * ring_span,
            theta_edges[column],
            theta_edges[column + 1],
        )
        canvas.create_polygon(points, fill="", outline="#ffffff", width=4)
        canvas.create_polygon(points, fill="", outline="#111827", width=2)

    def _polar_cell_points(
        self,
        cx: float,
        cy: float,
        scale: float,
        r_inner: float,
        r_outer: float,
        theta_start: float,
        theta_end: float,
    ) -> list[float]:
        n_arc = 16
        points: list[tuple[float, float]] = []
        for i in range(n_arc):
            t = theta_start + (theta_end - theta_start) * i / (n_arc - 1)
            points.append((cx + r_outer * scale * math.cos(t), cy - r_outer * scale * math.sin(t)))
        for i in range(n_arc - 1, -1, -1):
            t = theta_start + (theta_end - theta_start) * i / (n_arc - 1)
            points.append((cx + r_inner * scale * math.cos(t), cy - r_inner * scale * math.sin(t)))
        flat: list[float] = []
        for x, y in points:
            flat.extend((x, y))
        return flat

    def _draw_rgb(self) -> None:
        canvas = self.canvases["delay"]
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        margin_l, margin_r, margin_t, margin_b = 78, 188, 56, 68
        plot_w = max(10, w - margin_l - margin_r)
        plot_h = max(10, h - margin_t - margin_b)
        total_disp, x_groups, y_groups = self._prepare_response_plot_matrix(
            0,
            self.data.n_bins - 1,
        )
        delay_disp, entropy_disp, _x_groups_temporal, _y_groups_temporal = (
            self._grouped_temporal_metric_matrices(0.0)
        )
        n_rows = len(y_groups)
        cell_x, cell_y, grid_w, grid_h = spatial_grid_dimensions(
            plot_w,
            plot_h,
            len(x_groups),
            n_rows,
            minimum_cell_width=4.0,
        )
        x0 = margin_l + (plot_w - grid_w) / 2
        y0 = margin_t + (plot_h - grid_h) / 2
        _response_low, response_high = nonnegative_response_range(total_disp)
        max_total = max(response_high, 1.0)
        min_delay, max_delay = self._time_axis_range_ms()
        delay_span = max(max_delay - min_delay, 1.0)

        if self.polar_layout_var.get():
            self._draw_rgb_polar(
                total_disp,
                delay_disp,
                entropy_disp,
                x_groups,
                y_groups,
                max_total,
                min_delay,
                delay_span,
            )
            return

        canvas.create_text(20, 22, anchor="w", text="RGB composite", font=("TkDefaultFont", 13, "bold"), fill="#1d1d1f")
        canvas.create_text(
            20,
            44,
            anchor="w",
            text=f"R {self.value_mode_var.get()}; G count-rate-peak delay; B temporal entropy",
            fill="#667085",
        )

        for display_y in range(n_rows):
            y = y0 + display_y * cell_y
            for group_idx, (x_start, x_end) in enumerate(x_groups):
                color = rgb_response_color(
                    total_disp[display_y][group_idx],
                    delay_disp[display_y][group_idx],
                    entropy_disp[display_y][group_idx],
                    max_total, min_delay, delay_span,
                )
                missing = color is None
                fill = "#e6e8eb" if missing else hex_color(color)
                x = x0 + group_idx * cell_x
                canvas.create_rectangle(
                    x,
                    y,
                    x + cell_x,
                    y + cell_y,
                    fill=fill,
                    outline="#ffffff",
                    width=0,
                )
                if missing:
                    self._draw_missing_hatch(canvas, x, y, x + cell_x, y + cell_y)
        self._draw_selection_outline(
            canvas,
            x0,
            y0,
            cell_x,
            cell_y,
            x_groups,
            y_groups,
        )
        self._draw_axes(
            canvas,
            x0,
            y0,
            cell_x,
            cell_y,
            grid_w,
            grid_h,
            x_groups,
            y_groups,
        )
        legend_x = min(x0 + grid_w + 34, w - 154)
        legend_y = y0
        for i, (label, color) in enumerate(
            ((f"R {value_mode_unit(self.value_mode_var.get())}", "#dc2626"), ("G delay", "#16a34a"), ("B entropy", "#2563eb"))
        ):
            y = legend_y + i * 26
            canvas.create_rectangle(legend_x, y, legend_x + 16, y + 16, fill=color, outline="")
            canvas.create_text(legend_x + 24, y + 8, anchor="w", text=label, fill="#475467")
        missing_y = legend_y + 82
        canvas.create_rectangle(
            legend_x,
            missing_y,
            legend_x + 16,
            missing_y + 16,
            fill="#e6e8eb",
            outline="#c4c6ca",
        )
        self._draw_missing_hatch(
            canvas,
            legend_x,
            missing_y,
            legend_x + 16,
            missing_y + 16,
        )
        canvas.create_text(
            legend_x + 24,
            missing_y + 8,
            anchor="w",
            text="No occupancy",
            fill="#6e6e73",
        )
        self._canvas_layouts["delay"] = {
            "geometry": "rectangle",
            "x0": x0,
            "y0": y0,
            "cell": cell_x,
            "cell_y": cell_y,
            "grid_w": grid_w,
            "grid_h": grid_h,
            "x_groups": x_groups,
            "y_groups": y_groups,
        }

    def _draw_rgb_polar(
        self,
        total_disp: list[list[float | None]],
        delay_disp: list[list[float | None]],
        entropy_disp: list[list[float | None]],
        x_groups: list[AxisGroup],
        y_groups: list[AxisGroup],
        max_total: float,
        min_delay: float,
        delay_span: float,
    ) -> None:
        canvas = self.canvases["delay"]
        canvas.delete("all")
        w, h = max(canvas.winfo_width(), 200), max(canvas.winfo_height(), 160)
        angular_edges = self.data.spatial_axes.grouped_edges(x_groups)
        if not angular_edges:
            self._canvas_layouts.pop("delay", None)
            canvas.create_text(w / 2, h / 2, text="Polar view needs angular coordinates", fill="#475467")
            return
        n_rows = len(y_groups)
        ring_span = polar_ring_span(n_rows)
        radius_units = INNER_BLANK_ROWS + n_rows * ring_span + POLAR_PAD_ROWS
        scale = max(4.0, min((w - 220) / (2 * radius_units), (h - 130) / (2 * radius_units)))
        cx = w / 2
        cy = h / 2 + 22
        canvas.create_text(20, 22, anchor="w", text="RGB composite", font=("TkDefaultFont", 15, "bold"), fill="#111827")
        canvas.create_text(
            20,
            44,
            anchor="w",
            text=(
                f"Polar layout; R {self.value_mode_var.get()}; G count-rate-peak delay; "
                "B temporal entropy"
            ),
            fill="#667085",
        )
        canvas.create_oval(
            cx - INNER_BLANK_ROWS * scale,
            cy - INNER_BLANK_ROWS * scale,
            cx + INNER_BLANK_ROWS * scale,
            cy + INNER_BLANK_ROWS * scale,
            fill="#f8fafc",
            outline="#e5e7eb",
        )
        theta_edges = [math.radians(90 - angle) for angle in angular_edges]
        if self.polar_radius_var.get() == POLAR_RADIUS_MODES[0]:
            ring_rows = sorted(range(n_rows), key=lambda index: y_groups[index][0])
        else:
            ring_rows = list(range(n_rows - 1, -1, -1))

        for ring_idx, display_row in enumerate(ring_rows):
            for column in range(len(x_groups)):
                color = rgb_response_color(
                    total_disp[display_row][column],
                    delay_disp[display_row][column],
                    entropy_disp[display_row][column],
                    max_total, min_delay, delay_span,
                )
                missing = color is None
                fill = "#e6e8eb" if missing else hex_color(color)
                points = self._polar_cell_points(
                    cx,
                    cy,
                    scale,
                    INNER_BLANK_ROWS + ring_idx * ring_span,
                    INNER_BLANK_ROWS + (ring_idx + 1) * ring_span,
                    theta_edges[column],
                    theta_edges[column + 1],
                )
                canvas.create_polygon(
                    points,
                    fill=fill,
                    outline="#c4c6ca" if missing else "",
                    stipple="gray25" if missing else "",
                )

        self._draw_polar_selection_outline(
            canvas,
            cx,
            cy,
            scale,
            theta_edges,
            x_groups,
            y_groups,
            ring_rows,
            ring_span,
        )
        outer_r = (INNER_BLANK_ROWS + n_rows * ring_span) * scale
        canvas.create_oval(cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r, outline="#475467")
        legend_x = min(cx + outer_r + 26, w - 154)
        legend_y = max(64.0, cy - 40.0)
        for index, (label, color) in enumerate(
            (
                (f"R {value_mode_unit(self.value_mode_var.get())}", "#dc2626"),
                ("G delay", "#16a34a"),
                ("B entropy", "#2563eb"),
            )
        ):
            y = legend_y + index * 26
            canvas.create_rectangle(legend_x, y, legend_x + 16, y + 16, fill=color, outline="")
            canvas.create_text(legend_x + 24, y + 8, anchor="w", text=label, fill="#475467")
        missing_y = legend_y + 82
        canvas.create_rectangle(
            legend_x,
            missing_y,
            legend_x + 16,
            missing_y + 16,
            fill="#e6e8eb",
            outline="#c4c6ca",
        )
        self._draw_missing_hatch(
            canvas,
            legend_x,
            missing_y,
            legend_x + 16,
            missing_y + 16,
        )
        canvas.create_text(
            legend_x + 24,
            missing_y + 8,
            anchor="w",
            text="No occupancy",
            fill="#6e6e73",
        )
        self._canvas_layouts["delay"] = {
            "geometry": "polar",
            "cx": cx,
            "cy": cy,
            "scale": scale,
            "angular_edges_deg": angular_edges,
            "x_groups": x_groups,
            "y_groups": y_groups,
            "ring_rows": ring_rows,
            "ring_span": ring_span,
        }

    def _all_positions_timeline_values(
        self,
        unit_idx: int,
        time_groups: list[AxisGroup],
    ) -> list[float]:
        return self.data.all_positions_timeline_values(
            unit_idx,
            time_groups,
            self.value_mode_var.get(),
        )

    def _ensure_timeline_preview_images(
        self,
        canvas: tk.Canvas,
        unit_idx: int,
        visible_bins: list[int],
        time_groups: list[AxisGroup],
        x_groups: list[AxisGroup],
        y_groups: list[AxisGroup],
        smooth_radius: int,
        cell_width: float,
        cell_height: float,
        tile_positions: dict[int, tuple[float, float]],
        atlas_width: int,
        atlas_height: int,
    ) -> float:
        cache_key = (
            id(self.data),
            unit_idx,
            self.value_mode_var.get(),
            tuple(time_groups),
            tuple(visible_bins),
            tuple(x_groups),
            tuple(y_groups),
            smooth_radius,
            self.palette_var.get(),
            self.polar_layout_var.get(),
            self.polar_radius_var.get(),
            round(cell_width, 6),
            round(cell_height, 6),
            tuple((bin_idx, *tile_positions[bin_idx]) for bin_idx in visible_bins),
            atlas_width,
            atlas_height,
        )
        if self._timeline_preview_cache_key == cache_key:
            return self._timeline_preview_high

        visible_groups = [time_groups[bin_idx] for bin_idx in visible_bins]
        prepared_frames = self.data.spatial_group_response_frames(
            unit_idx,
            visible_groups,
            self.value_mode_var.get(),
            y_groups,
            x_groups,
            smooth_radius=smooth_radius,
        )
        prepared_by_bin = {
            bin_idx: _nullable_array_list(prepared_frames[frame_index])
            for frame_index, bin_idx in enumerate(visible_bins)
        }
        finite_values = prepared_frames[np.isfinite(prepared_frames)]
        high = float(finite_values.max()) if finite_values.size else 0.0

        high = max(high, 1.0)
        palette = self.palette_var.get()
        color_for_value = lambda value, high=high, palette=palette: palette_color(value, 0.0, high, palette)
        if self.polar_layout_var.get():
            angular_edges = self.data.spatial_axes.grouped_edges(x_groups)
            if self.polar_radius_var.get() == POLAR_RADIUS_MODES[0]:
                ring_rows = sorted(range(len(y_groups)), key=lambda index: y_groups[index][0])
            else:
                ring_rows = list(range(len(y_groups) - 1, -1, -1))
            ring_span = polar_ring_span(len(y_groups))
            polar_tiles = [
                (
                    prepared_by_bin[bin_idx],
                    *tile_positions[bin_idx],
                    cell_width,
                    angular_edges,
                    ring_rows,
                    ring_span,
                )
                for bin_idx in visible_bins
            ]
            ppm = polar_matrix_atlas_ppm_data(
                polar_tiles,
                atlas_width,
                atlas_height,
                color_for_value,
            )
        else:
            tiles = [
                (
                    prepared_by_bin[bin_idx],
                    *tile_positions[bin_idx],
                    cell_width,
                    cell_height,
                )
                for bin_idx in visible_bins
            ]
            ppm = matrix_atlas_ppm_data(
                tiles,
                atlas_width,
                atlas_height,
                color_for_value,
            )
        atlas = tk.PhotoImage(master=canvas, data=ppm, format="PPM")

        self._timeline_preview_cache_key = cache_key
        self._timeline_preview_images = {-1: atlas}
        self._timeline_preview_high = high
        return high

    def _timeline_mini_layout(
        self,
        canvas: tk.Canvas,
        width: float,
        height: float,
        mini_top: float,
        visible_count: int,
        x_count: int,
        y_count: int,
    ) -> dict[str, float | int]:
        try:
            screen_w = float(canvas.winfo_screenwidth())
            screen_h = float(canvas.winfo_screenheight())
        except tk.TclError:
            screen_w, screen_h = width, height
        try:
            window = canvas.winfo_toplevel()
            window_w = float(window.winfo_width())
            window_h = float(window.winfo_height())
        except tk.TclError:
            window_w, window_h = width, height

        count = max(1, int(visible_count))
        x_count = max(1, int(x_count))
        y_count = max(1, int(y_count))
        gap_x = max(1.0, min(3.0, width * 0.002))
        label_gap = 4.0
        label_height = 12.0
        row_gap = max(10.0, min(16.0, height * 0.014))
        left = 44.0
        right_pad = 44.0
        available_w = max(120.0, width - left - right_pad)
        base_grid_h = min(78.0, max(44.0, min(screen_h * 0.085, window_h * 0.12)))
        density_scale = min(1.0, max(0.35, math.sqrt(50.0 / count)))
        target_grid_h = max(18.0, base_grid_h * density_scale)
        target_aspect = (
            SINGLETON_Y_REFERENCE_COLUMNS / SINGLETON_Y_REFERENCE_ROWS
            if y_count == 1
            else x_count / y_count
        )
        target_grid_w = target_grid_h * target_aspect
        target_grid_w = max(target_grid_w, 2.0 * x_count)
        target_grid_h = target_grid_w / target_aspect
        max_cols_by_width = max(1, int((available_w + gap_x) // max(1.0, target_grid_w + gap_x)))
        max_cols_by_screen = max(1, int((min(screen_w, window_w, width) - left - right_pad + gap_x) // max(1.0, target_grid_w + gap_x)))
        cols = min(count, max(1, min(max_cols_by_width, max_cols_by_screen)))
        slot_w = max(1.0, (available_w - (cols - 1) * gap_x) / cols)
        grid_w = min(target_grid_w, slot_w)
        cell_x = max(2.0, grid_w / x_count)
        grid_w = cell_x * x_count
        grid_h = grid_w / target_aspect
        cell_y = grid_h / y_count
        row_step = grid_h + label_gap + label_height + row_gap
        rows = int(math.ceil(count / cols))
        return {
            "left": left,
            "cols": cols,
            "rows": rows,
            "gap_x": gap_x,
            "label_gap": label_gap,
            "label_height": label_height,
            "row_gap": row_gap,
            "slot_w": slot_w,
            "cell": cell_x,
            "cell_y": cell_y,
            "grid_w": grid_w,
            "grid_h": grid_h,
            "row_step": row_step,
        }

    def _draw_timeline(self) -> None:
        canvas = self.canvases["timeline"]
        canvas.delete("all")
        canvas_width = canvas.winfo_width()
        canvas_height = canvas.winfo_height()
        if canvas_width <= 1 and hasattr(self, "notebook"):
            canvas_width = max(canvas_width, self.notebook.winfo_width() - 20)
            canvas_height = max(canvas_height, self.notebook.winfo_height() - 34)
        w, h = max(canvas_width, 300), max(canvas_height, 280)
        unit_idx = self.unit_idx.get()
        time_groups = self._time_groups()
        display_bins = len(time_groups)
        visible_bins = self._visible_timeline_bins(display_bins)
        time_totals = self._all_positions_timeline_values(unit_idx, time_groups)
        axis_start_ms, axis_end_ms = self._time_axis_range_ms()
        time_group_centers_ms = [
            self._time_group_center_ms(bin_idx) for bin_idx in range(display_bins)
        ]
        time_group_end_bounds_ms = [
            self._time_group_bounds_ms(bin_idx)[1] for bin_idx in range(display_bins)
        ]
        timing_warning = " Negative bins may include previous-stimulus responses." if axis_start_ms < 0.0 else ""
        canvas.create_text(20, 22, anchor="w", text=f"Timeline and {display_bins} bin maps", font=("TkDefaultFont", 15, "bold"), fill="#111827")
        canvas.create_text(
            20,
            44,
            anchor="w",
            text=(
                f"Timeline selection {self._display_range_label()}; "
                f"target width {format_ms(self._time_group_size() * self._base_bin_ms())} ms; "
                "maps show actual time intervals; "
                f"{self.value_mode_var.get()}."
                f"{timing_warning}"
            ),
            fill="#667085",
        )

        chart_x, chart_y = 64, 78
        chart_w = max(320, w - 140)
        chart_h = 62
        selected_values: list[float] | None = None
        if self.selected_cell is not None:
            y_start, y_end, x_start, x_end = self.selected_cell
            selected_values_optional = self._group_response_values(
                y_start,
                y_end,
                x_start,
                x_end,
            )
            selected_values = [
                float(value) if value is not None else 0.0
                for value in selected_values_optional
            ]
        blue_high = timeline_response_high(time_totals)
        red_high = (
            timeline_response_high(selected_values)
            if selected_values is not None
            else None
        )
        zero_x: float | None = None
        if axis_start_ms <= 0.0 <= axis_end_ms and axis_end_ms > axis_start_ms:
            zero_x = chart_x + chart_w * (0.0 - axis_start_ms) / (axis_end_ms - axis_start_ms)
            if axis_start_ms < 0.0:
                canvas.create_rectangle(chart_x, chart_y, zero_x, chart_y + chart_h, fill="#f8fafc", outline="")
        canvas.create_rectangle(chart_x, chart_y, chart_x + chart_w, chart_y + chart_h, outline="#cbd5e1")
        if zero_x is not None:
            canvas.create_line(zero_x, chart_y, zero_x, chart_y + chart_h, fill="#7c3aed", width=1, dash=(4, 3))
            canvas.create_text(zero_x + 4, chart_y + 5, anchor="nw", text="VS 0 ms", fill="#6d28d9", font=("TkDefaultFont", 10, "bold"))

        legend_y = chart_y - 11
        canvas.create_line(chart_x, legend_y, chart_x + 16, legend_y, fill="#2563eb", width=2)
        all_positions_label = (
            "All positions (sum)"
            if self.value_mode_var.get() == VALUE_MODE_COUNT
            else "All positions (weighted mean)"
        )
        canvas.create_text(
            chart_x + 21,
            legend_y,
            anchor="w",
            text=all_positions_label,
            fill="#2563eb",
            font=("TkDefaultFont", 10),
        )
        if self.selected_cell is not None:
            canvas.create_line(chart_x + 196, legend_y, chart_x + 212, legend_y, fill="#dc2626", width=2)
            canvas.create_text(chart_x + 217, legend_y, anchor="w", text="Selected cell", fill="#dc2626", font=("TkDefaultFont", 10))
        points = timeline_chart_points(
            time_totals,
            time_group_centers_ms,
            (axis_start_ms, axis_end_ms),
            blue_high,
            (chart_x, chart_y, chart_w, chart_h),
        )
        if len(points) >= 4:
            canvas.create_line(*points, fill="#2563eb", width=2, smooth=False)
        elif len(points) == 2:
            canvas.create_oval(
                points[0] - 2,
                points[1] - 2,
                points[0] + 2,
                points[1] + 2,
                fill="#2563eb",
                outline="",
            )
        if selected_values is not None:
            assert red_high is not None
            selected_points = timeline_chart_points(
                selected_values,
                time_group_centers_ms,
                (axis_start_ms, axis_end_ms),
                red_high,
                (chart_x, chart_y, chart_w, chart_h),
            )
            if len(selected_points) >= 4:
                canvas.create_line(
                    *selected_points,
                    fill="#dc2626",
                    width=1.8,
                    smooth=False,
                )
            elif len(selected_points) == 2:
                canvas.create_oval(
                    selected_points[0] - 2,
                    selected_points[1] - 2,
                    selected_points[0] + 2,
                    selected_points[1] + 2,
                    fill="#dc2626",
                    outline="",
                )
        red_axis_x = chart_x - 20
        blue_axis_x = chart_x + chart_w + 20
        axis_font = ("TkDefaultFont", 10)
        if red_high is not None:
            canvas.create_line(red_axis_x, chart_y, red_axis_x, chart_y + chart_h, fill="#dc2626", width=1)
            canvas.create_line(red_axis_x - 4, chart_y, red_axis_x, chart_y, fill="#dc2626")
            canvas.create_line(red_axis_x - 4, chart_y + chart_h, red_axis_x, chart_y + chart_h, fill="#dc2626")
            canvas.create_text(
                red_axis_x - 7,
                chart_y,
                anchor="e",
                text=format_response_value(red_high, self.value_mode_var.get()),
                fill="#dc2626",
                font=axis_font,
            )
            canvas.create_text(
                red_axis_x - 7,
                chart_y + chart_h,
                anchor="e",
                text="0",
                fill="#dc2626",
                font=axis_font,
            )
        canvas.create_line(blue_axis_x, chart_y, blue_axis_x, chart_y + chart_h, fill="#2563eb", width=1)
        canvas.create_line(blue_axis_x, chart_y, blue_axis_x + 4, chart_y, fill="#2563eb")
        canvas.create_line(blue_axis_x, chart_y + chart_h, blue_axis_x + 4, chart_y + chart_h, fill="#2563eb")
        canvas.create_text(
            blue_axis_x + 7,
            chart_y,
            anchor="w",
            text=format_response_value(blue_high, self.value_mode_var.get()),
            fill="#2563eb",
            font=axis_font,
        )
        canvas.create_text(blue_axis_x + 7, chart_y + chart_h, anchor="w", text="0", fill="#2563eb", font=axis_font)
        if self._has_time_selection():
            selected_start_ms, selected_end_ms = self._timeline_selected_time_bounds_ms()
            time_span_ms = max(axis_end_ms - axis_start_ms, self._base_bin_ms())
            range_x0 = chart_x + chart_w * (selected_start_ms - axis_start_ms) / time_span_ms
            range_x1 = chart_x + chart_w * (selected_end_ms - axis_start_ms) / time_span_ms
            canvas.create_rectangle(range_x0, chart_y, range_x1, chart_y + chart_h, outline="#16a34a", width=1)
        max_tick_intervals = 5
        tick_step = max(1, int(math.ceil(display_bins / max_tick_intervals)))
        tick_boundaries = list(range(0, display_bins + 1, tick_step))
        if tick_boundaries[-1] != display_bins:
            tick_boundaries.append(display_bins)
        for boundary in tick_boundaries:
            time_ms = axis_start_ms if boundary == 0 else self._time_group_bounds_ms(boundary - 1)[1]
            x = chart_x + chart_w * timeline_position_fraction(
                time_ms,
                axis_start_ms,
                axis_end_ms,
            )
            anchor = "w" if boundary == 0 else ("e" if boundary == display_bins else "center")
            canvas.create_line(x, chart_y + chart_h, x, chart_y + chart_h + 4, fill="#64748b")
            canvas.create_text(
                x,
                chart_y + chart_h + 17,
                anchor=anchor,
                text=format_ms(time_ms),
                fill="#475467",
                font=("TkDefaultFont", 10),
            )
        canvas.create_text(
            chart_x + chart_w / 2,
            chart_y + chart_h + 36,
            anchor="center",
            text="Time from VS onset (ms)",
            fill="#475467",
            font=("TkDefaultFont", 10),
        )

        mini_top = chart_y + chart_h + 54
        preview_x_groups = self._x_groups()
        preview_y_groups = self._display_y_groups()
        polar_edges = self.data.spatial_axes.grouped_edges(preview_x_groups)
        if self.polar_layout_var.get() and not polar_edges:
            self._canvas_layouts.pop("timeline", None)
            self._timeline_cells.clear()
            self._timeline_cells_by_bin.clear()
            canvas.create_text(20, mini_top, anchor="w", text="Polar view needs angular coordinates", fill="#475467")
            canvas.configure(scrollregion=(0, 0, w, mini_top + 30))
            return
        smooth_radius = self._smooth_radius()
        preview_ring_span = polar_ring_span(len(preview_y_groups))
        if self.polar_layout_var.get():
            polar_diameter_units = 2 * (
                INNER_BLANK_ROWS + len(preview_y_groups) * preview_ring_span
            )
            layout_x_count = polar_diameter_units
            layout_y_count = polar_diameter_units
        else:
            layout_x_count = len(preview_x_groups)
            layout_y_count = len(preview_y_groups)
        mini_layout = self._timeline_mini_layout(
            canvas,
            w,
            h,
            mini_top,
            len(visible_bins),
            layout_x_count,
            layout_y_count,
        )
        cols = int(mini_layout["cols"])
        rows = int(mini_layout["rows"])
        gap_x = float(mini_layout["gap_x"])
        label_gap = float(mini_layout["label_gap"])
        label_height = float(mini_layout["label_height"])
        row_gap = float(mini_layout["row_gap"])
        slot_w = float(mini_layout["slot_w"])
        preview_cell_x = float(mini_layout["cell"])
        preview_cell_y = float(mini_layout.get("cell_y", preview_cell_x))
        preview_grid_w = float(mini_layout["grid_w"])
        preview_grid_h = float(mini_layout["grid_h"])
        row_step = float(mini_layout["row_step"])
        mini_left = float(mini_layout["left"])
        tile_positions: dict[int, tuple[float, float]] = {}
        for visible_idx, bin_idx in enumerate(visible_bins):
            row = visible_idx // cols
            col = visible_idx % cols
            slot_x = mini_left + col * (slot_w + gap_x)
            x0 = slot_x + max(0.0, (slot_w - preview_grid_w) / 2.0)
            tile_positions[bin_idx] = (x0 - mini_left, row * row_step)
        atlas_width = max(
            1,
            int(math.ceil(max((x + preview_grid_w for x, _y in tile_positions.values()), default=1.0))),
        )
        atlas_height = max(
            1,
            int(math.ceil(max((y + preview_grid_h for _x, y in tile_positions.values()), default=1.0))),
        )
        self._ensure_timeline_preview_images(
            canvas,
            unit_idx,
            visible_bins,
            time_groups,
            preview_x_groups,
            preview_y_groups,
            smooth_radius,
            preview_cell_x,
            preview_cell_y,
            tile_positions,
            atlas_width,
            atlas_height,
        )
        canvas.create_image(
            mini_left,
            mini_top,
            anchor="nw",
            image=self._timeline_preview_images[-1],
        )
        self._canvas_layouts["timeline"] = {
            "chart_x": chart_x,
            "chart_y": chart_y,
            "chart_w": chart_w,
            "chart_h": chart_h,
            "mini_top": mini_top,
            "mini_w": slot_w,
            "mini_h": preview_grid_h,
            "mini_left": mini_left,
            "gap_x": gap_x,
            "label_gap": label_gap,
            "label_height": label_height,
            "row_gap": row_gap,
            "row_step": row_step,
            "cols": cols,
            "display_bins": display_bins,
            "visible_bins": visible_bins,
            "axis_start_ms": axis_start_ms,
            "axis_end_ms": axis_end_ms,
            "time_group_end_bounds_ms": time_group_end_bounds_ms,
        }
        self._timeline_cells = []
        self._timeline_cells_by_bin = {}
        selected_start, selected_end = self._timeline_selected_source_bins()
        has_time_selection = self._has_time_selection()

        for visible_idx, bin_idx in enumerate(visible_bins):
            source_start, source_end = time_groups[bin_idx]
            row = visible_idx // cols
            col = visible_idx % cols
            slot_x = mini_left + col * (slot_w + gap_x)
            x0 = slot_x + max(0.0, (slot_w - preview_grid_w) / 2.0)
            y0 = mini_top + row * row_step
            cell_x = preview_cell_x
            cell_y = preview_cell_y
            grid_w = preview_grid_w
            grid_h = preview_grid_h
            timeline_layout: dict[str, object] = {
                "geometry": "polar" if self.polar_layout_var.get() else "rectangle",
                "bin_idx": bin_idx,
                "source_start": source_start,
                "source_end": source_end,
                "x0": x0,
                "y0": y0,
                "cell": cell_x,
                "cell_y": cell_y,
                "grid_w": grid_w,
                "grid_h": grid_h,
                "label_gap": label_gap,
                "label_height": label_height,
                "x_groups": preview_x_groups,
                "y_groups": preview_y_groups,
            }
            self._timeline_cells.append(timeline_layout)
            self._timeline_cells_by_bin[bin_idx] = timeline_layout
            if self.polar_layout_var.get():
                timeline_layout.update(
                    {
                        "cx": x0 + grid_w / 2.0,
                        "cy": y0 + grid_h / 2.0,
                        "scale": cell_x,
                        "angular_edges_deg": polar_edges,
                        "ring_span": preview_ring_span,
                        "ring_rows": (
                            sorted(
                                range(len(preview_y_groups)),
                                key=lambda index: preview_y_groups[index][0],
                            )
                            if self.polar_radius_var.get() == POLAR_RADIUS_MODES[0]
                            else list(range(len(preview_y_groups) - 1, -1, -1))
                        ),
                    }
                )
            in_selected_range = source_start <= selected_end and source_end >= selected_start
            if has_time_selection and in_selected_range:
                outline = "#16a34a"
                width_line = 2
            else:
                outline = "#cbd5e1"
                width_line = 1
            if self.polar_layout_var.get():
                canvas.create_oval(x0, y0, x0 + grid_w, y0 + grid_h, outline=outline, width=width_line)
            else:
                canvas.create_rectangle(x0, y0, x0 + grid_w, y0 + grid_h, outline=outline, width=width_line)
            label_color = "#15803d" if has_time_selection and in_selected_range else "#475467"
            label_font = ("TkDefaultFont", 10, "bold") if has_time_selection and in_selected_range else ("TkDefaultFont", 10)
            canvas.create_text(
                x0,
                y0 + grid_h + label_gap,
                anchor="nw",
                text=self._time_group_label(bin_idx),
                fill=label_color,
                font=label_font,
            )
        content_bottom = (
            mini_top
            + max(0, rows - 1) * row_step
            + preview_grid_h
            + label_gap
            + label_height
            + 12
        )
        last_col_count = min(cols, len(visible_bins))
        content_right = max(
            w,
            blue_axis_x + 54,
            mini_left
            + last_col_count * slot_w
            + max(0, last_col_count - 1) * gap_x
            + 44,
        )
        canvas.configure(scrollregion=(0, 0, content_right, max(h, content_bottom)))
        self._restore_timeline_scroll()

    def _canvas_to_cell(self, key: str, event: tk.Event) -> CellRef | None:
        layout = self._canvas_layouts.get(key)
        if not layout or "cell" not in layout:
            return None
        x0 = layout["x0"]
        y0 = layout["y0"]
        cell_x = layout["cell"]
        cell_y = layout.get("cell_y", cell_x)
        grid_w = layout["grid_w"]
        grid_h = layout["grid_h"]
        if not (x0 <= event.x < x0 + grid_w and y0 <= event.y < y0 + grid_h):
            return None
        group_idx = int((event.x - x0) // cell_x)
        display_y = int((event.y - y0) // cell_y)
        x_groups = layout.get("x_groups") or self._x_groups()
        y_groups = layout.get("y_groups") or self._display_y_groups()
        if not (0 <= group_idx < len(x_groups) and 0 <= display_y < len(y_groups)):
            return None
        y_start, y_end = y_groups[display_y]
        x_start, x_end = x_groups[group_idx]
        return y_start, y_end, x_start, x_end

    def _timeline_layout_at_point(
        self,
        event_x: float,
        event_y: float,
        *,
        include_label: bool,
    ) -> dict[str, object] | None:
        """Find the one timeline mini-map candidate at a canvas coordinate."""
        timeline_layout = self._canvas_layouts.get("timeline")
        if not timeline_layout or not self._timeline_cells:
            return None
        mini_left = float(timeline_layout["mini_left"])
        mini_top = float(timeline_layout["mini_top"])
        slot_w = float(timeline_layout["mini_w"])
        gap_x = float(timeline_layout["gap_x"])
        row_step = float(timeline_layout["row_step"])
        cols = max(1, int(timeline_layout["cols"]))
        relative_x = event_x - mini_left
        relative_y = event_y - mini_top
        slot_stride = slot_w + gap_x
        if relative_x < 0.0 or relative_y < 0.0 or slot_stride <= 0.0 or row_step <= 0.0:
            return None
        column = int(relative_x // slot_stride)
        row = int(relative_y // row_step)
        if not (0 <= column < cols and row >= 0):
            return None
        candidate_index = row * cols + column
        if not (0 <= candidate_index < len(self._timeline_cells)):
            return None
        candidate = self._timeline_cells[candidate_index]
        x0 = float(candidate["x0"])
        y0 = float(candidate["y0"])
        grid_w = float(candidate["grid_w"])
        grid_h = float(candidate["grid_h"])
        if include_label:
            bottom = y0 + grid_h + float(candidate.get("label_gap", 4.0)) + float(
                candidate.get("label_height", 12.0)
            )
            inside = x0 <= event_x <= x0 + grid_w and y0 <= event_y <= bottom
        else:
            inside = x0 <= event_x < x0 + grid_w and y0 <= event_y < y0 + grid_h
        return candidate if inside else None

    def _timeline_bin_at(self, event: tk.Event) -> int | None:
        layout = self._canvas_layouts.get("timeline")
        if not layout:
            return None
        canvas = self.canvases["timeline"]
        event_x = canvas.canvasx(event.x)
        event_y = canvas.canvasy(event.y)
        chart_x = layout.get("chart_x")
        chart_y = layout.get("chart_y")
        chart_w = layout.get("chart_w")
        chart_h = layout.get("chart_h")
        if (
            chart_x is not None
            and chart_y is not None
            and chart_w is not None
            and chart_h is not None
            and float(chart_x) <= event_x <= float(chart_x) + float(chart_w)
            and float(chart_y) <= event_y <= float(chart_y) + float(chart_h)
        ):
            display_bins = int(layout.get("display_bins", self._time_group_count()))
            axis_start_ms = layout.get("axis_start_ms")
            axis_end_ms = layout.get("axis_end_ms")
            end_bounds_ms = layout.get("time_group_end_bounds_ms")
            if (
                axis_start_ms is not None
                and axis_end_ms is not None
                and isinstance(end_bounds_ms, (list, tuple))
            ):
                fraction = max(
                    0.0,
                    min(1.0, (event_x - float(chart_x)) / float(chart_w)),
                )
                time_ms = float(axis_start_ms) + fraction * (
                    float(axis_end_ms) - float(axis_start_ms)
                )
                physical_bin = timeline_bin_index(time_ms, end_bounds_ms)
                if physical_bin is not None:
                    return max(0, min(display_bins - 1, physical_bin))
            bin_idx = int((event_x - float(chart_x)) / (float(chart_w) / display_bins))
            return max(0, min(display_bins - 1, bin_idx))
        cell_layout = self._timeline_layout_at_point(event_x, event_y, include_label=True)
        return int(cell_layout["bin_idx"]) if cell_layout is not None else None

    def _timeline_cell_at(self, event: tk.Event) -> tuple[int, CellRef] | None:
        canvas = self.canvases["timeline"]
        event_x = canvas.canvasx(event.x)
        event_y = canvas.canvasy(event.y)
        layout = self._timeline_layout_at_point(event_x, event_y, include_label=False)
        if layout is None:
            return None
        if layout.get("geometry") == "polar":
            polar_cell = self._polar_cell_from_layout(layout, event_x, event_y)
            if polar_cell is None:
                return None
            _ring_idx, cell_ref = polar_cell
            return int(layout["bin_idx"]), cell_ref
        x0 = float(layout["x0"])
        y0 = float(layout["y0"])
        cell_x = float(layout["cell"])
        cell_y = float(layout.get("cell_y", cell_x))
        group_idx = int((event_x - x0) // cell_x)
        display_y = int((event_y - y0) // cell_y)
        x_groups = layout.get("x_groups") or self._x_groups()
        y_groups = layout.get("y_groups") or self._display_y_groups()
        if 0 <= group_idx < len(x_groups) and 0 <= display_y < len(y_groups):
            y_start, y_end = y_groups[display_y]
            x_start, x_end = x_groups[group_idx]
            return int(layout["bin_idx"]), (y_start, y_end, x_start, x_end)
        return None

    def _polar_cell_at(self, key: str, event: tk.Event) -> tuple[int, CellRef] | None:
        layout = self._canvas_layouts.get(key)
        if not layout:
            return None
        canvas = self.canvases[key]
        return self._polar_cell_from_layout(layout, canvas.canvasx(event.x), canvas.canvasy(event.y))

    def _polar_cell_from_layout(
        self,
        layout: dict[str, object],
        event_x: float,
        event_y: float,
    ) -> tuple[int, CellRef] | None:
        cx = layout["cx"]
        cy = layout["cy"]
        scale = layout["scale"]
        edges = layout["angular_edges_deg"]
        if not edges:
            return None
        x_groups = layout.get("x_groups") or self._x_groups()
        y_groups = layout.get("y_groups") or self._display_y_groups()
        ring_rows = layout.get("ring_rows")
        if not isinstance(ring_rows, list):
            ring_rows = list(range(len(y_groups) - 1, -1, -1))
        dx = (event_x - cx) / scale
        dy = (cy - event_y) / scale
        radius = math.hypot(dx, dy)
        ring_span = max(float(layout.get("ring_span", 1.0)), 1e-9)
        if not (
            INNER_BLANK_ROWS
            <= radius
            < INNER_BLANK_ROWS + len(y_groups) * ring_span
        ):
            return None
        ring_idx = int(math.floor((radius - INNER_BLANK_ROWS) / ring_span))
        if not (0 <= ring_idx < len(ring_rows)):
            return None
        display_row = int(ring_rows[ring_idx])
        theta_deg = math.degrees(math.atan2(dy, dx))
        col = angular_column(edges, 90 - theta_deg)
        if col is None:
            return None
        y_start, y_end = y_groups[display_row]
        x_start, x_end = x_groups[col]
        return ring_idx, (y_start, y_end, x_start, x_end)

    def _on_canvas_motion(self, key: str, event: tk.Event) -> None:
        if self._selected_local_unit_index() is None:
            return
        if key in {"rf", "delay"}:
            if self._canvas_layouts.get(key, {}).get("geometry") == "polar":
                polar_cell = self._polar_cell_at(key, event)
                if polar_cell is not None:
                    ring_idx, cell = polar_cell
                    self._set_hover_cell(key, cell, event, extra=f"polar ring {ring_idx + 1}")
                else:
                    self._clear_canvas_hover(key)
            else:
                cell = self._canvas_to_cell(key, event)
                if cell is not None:
                    self._set_hover_cell(key, cell, event)
                else:
                    self._clear_canvas_hover(key)
        elif key == "timeline":
            cell = self._timeline_cell_at(event)
            if cell is not None:
                bin_idx, cell_ref = cell
                self._set_hover_cell(
                    key,
                    cell_ref,
                    event,
                    extra=f"timeline bin {self._time_group_label(bin_idx)}",
                    display_bin=bin_idx,
                )
            else:
                bin_idx = self._timeline_bin_at(event)
                if bin_idx is not None:
                    self.status_label.configure(text=f"Hover bin {self._time_group_label(bin_idx)}")
                self._clear_canvas_hover(key, keep_status=bin_idx is not None)

    def _on_canvas_click(self, key: str, event: tk.Event) -> None:
        self.canvases[key].focus_set()
        if self._selected_local_unit_index() is None:
            return
        if key in {"rf", "delay"}:
            if self._canvas_layouts.get(key, {}).get("geometry") == "polar":
                polar_cell = self._polar_cell_at(key, event)
                cell = polar_cell[1] if polar_cell is not None else None
            else:
                cell = self._canvas_to_cell(key, event)
            if cell is not None:
                self.selected_cell = cell
                self._update_all()
                self._publish_pairing_state_if_changed()
        elif key == "timeline":
            timeline_cell = self._timeline_cell_at(event)
            if timeline_cell is not None:
                bin_idx, cell = timeline_cell
                self.selected_cell = cell
            else:
                bin_idx = self._timeline_bin_at(event)
            if bin_idx is not None:
                self._select_timeline_bin(bin_idx, event)
                self._update_all()
                self._publish_pairing_state_if_changed()

    def _select_timeline_bin(self, bin_idx: int, event: tk.Event) -> None:
        if self._event_has_range_modifier(event):
            if self._timeline_range_anchor is None:
                self._timeline_range_anchor = self.range_start_var.get()
            start = min(self._timeline_range_anchor, bin_idx)
            end = max(self._timeline_range_anchor, bin_idx)
            self.range_start_var.set(start)
            self.range_end_var.set(end)
            self.bin_var.set(bin_idx)
            self._timeline_range_anchor = bin_idx
        else:
            self._timeline_range_anchor = bin_idx
            self.bin_var.set(bin_idx)
            self.range_start_var.set(bin_idx)
            self.range_end_var.set(bin_idx)
        self._sync_time_range_controls()

    def _event_has_range_modifier(self, event: tk.Event) -> bool:
        state = int(getattr(event, "state", 0) or 0)
        # Tk uses platform-dependent modifier bits. Include Shift, Control,
        # Option/Alt, Command/Meta candidates so the behavior works on macOS.
        modifier_mask = 0x100000 | 0x0001 | 0x0004 | 0x0008 | 0x0010 | 0x0020 | 0x0040 | 0x0080
        return bool(state & modifier_mask)

    def _clear_hover(self) -> None:
        had_hover = self._hover_signature is not None or self.hover_cell is not None
        for canvas in self.canvases.values():
            canvas.delete("hover")
        self.hover_cell = None
        self._hover_signature = None
        self._hover_tooltip_text = ""
        if had_hover and self._selected_local_unit_index() is not None:
            self._update_cell_label(cell=self.selected_cell)
        if self._selected_local_unit_index() is None:
            unit_id = self._selected_unit_id_value()
            self.status_label.configure(
                text=(
                    self._unit_filter_status(unit_id)
                    or (
                        f"N/A: cluster {unit_id} is not available in this session. "
                        "Use ←/→ to continue through the paired unit list."
                    )
                )
            )
            return
        self.status_label.configure(
            text=(
                f"x: {format_pos(self.data.x_positions[0])}..{format_pos(self.data.x_positions[-1])}  "
                f"y: {format_pos(self.data.y_positions[0])}..{format_pos(self.data.y_positions[-1])}  "
                f"time: {format_ms(self._time_axis_start_ms())}..{format_ms(self._time_axis_end_ms())} ms  "
                f"value: {self.value_mode_var.get()}"
            )
        )

    def _set_hover_cell(
        self,
        key: str,
        cell: CellRef,
        event: tk.Event,
        polygon: tuple[tuple[float, float], ...] | None = None,
        extra: str = "",
        display_bin: int | None = None,
    ) -> None:
        effective_bin = self.bin_var.get() if display_bin is None else int(display_bin)
        signature = (
            key,
            id(self.data),
            self.unit_idx.get(),
            cell,
            effective_bin,
            self.value_mode_var.get(),
            self.time_res_ms_var.get(),
            self.range_start_ms_var.get(),
            self.range_end_ms_var.get(),
            extra,
        )
        if signature != self._hover_signature:
            self._hover_signature = signature
            self.hover_cell = cell
            y_start, y_end, x_idx, x_end = cell
            self.status_label.configure(
                text=(
                    f"Hover {extra + '; ' if extra else ''}"
                    f"{self._y_group_text(y_start, y_end)}, {self._x_group_text(x_idx, x_end)}"
                )
            )
            self._update_cell_label(cell=cell, prefix="Hover\n", display_bin=display_bin)
            self._hover_tooltip_text = self._cell_tooltip_text(cell, display_bin=display_bin)
        self._draw_hover_overlay(
            key,
            cell,
            event,
            polygon=polygon,
            display_bin=display_bin,
            tooltip_text=self._hover_tooltip_text,
        )

    def _clear_canvas_hover(self, key: str, keep_status: bool = False) -> None:
        canvas = self.canvases.get(key)
        if canvas is not None:
            canvas.delete("hover")
        if self._hover_signature is None and self.hover_cell is None:
            return
        self.hover_cell = None
        self._hover_signature = None
        self._hover_tooltip_text = ""
        if self._selected_local_unit_index() is not None:
            self._update_cell_label(cell=self.selected_cell)

    def _draw_hover_overlay(
        self,
        key: str,
        cell: CellRef,
        event: tk.Event,
        polygon: tuple[tuple[float, float], ...] | None = None,
        display_bin: int | None = None,
        tooltip_text: str = "",
    ) -> None:
        canvas = self.canvases[key]
        canvas.delete("hover")
        y_start, _y_end, x_idx, _x_end = cell
        if polygon is not None:
            coords: list[float] = []
            for x, y in polygon:
                coords.extend((x, y))
            canvas.create_polygon(*coords, fill="", outline="#f97316", width=3, tags="hover")
        elif key in {"rf", "delay"} and self._canvas_layouts.get(key, {}).get("geometry") != "polar":
            layout = self._canvas_layouts.get(key)
            if layout:
                y_groups = layout.get("y_groups") or self._display_y_groups()
                display_y = next((idx for idx, (start, end) in enumerate(y_groups) if start <= y_start <= end), None)
                if display_y is not None:
                    x_groups = layout.get("x_groups") or self._x_groups()
                    group_idx = next((idx for idx, (start, end) in enumerate(x_groups) if start <= x_idx <= end), 0)
                    x0 = layout["x0"]
                    y0 = layout["y0"]
                    cell_x = layout["cell"]
                    cell_y = layout.get("cell_y", cell_x)
                    x = x0 + group_idx * cell_x
                    y = y0 + display_y * cell_y
                    canvas.create_rectangle(
                        x + 1,
                        y + 1,
                        x + cell_x - 1,
                        y + cell_y - 1,
                        outline="#f97316",
                        width=3,
                        tags="hover",
                    )
        elif key in {"rf", "delay"}:
            polar = self._polar_cell_at(key, event)
            layout = self._canvas_layouts.get(key)
            if polar is not None and layout:
                ring_idx, polar_cell = polar
                _y_start, _y_end, x_start, _x_end = polar_cell
                x_groups = layout.get("x_groups") or self._x_groups()
                col = next((idx for idx, (start, end) in enumerate(x_groups) if start <= x_start <= end), 0)
                theta_edges = [math.radians(90 - angle) for angle in layout["angular_edges_deg"]]
                points = self._polar_cell_points(
                    layout["cx"],
                    layout["cy"],
                    layout["scale"],
                    INNER_BLANK_ROWS + ring_idx * float(layout.get("ring_span", 1.0)),
                    INNER_BLANK_ROWS + (ring_idx + 1) * float(layout.get("ring_span", 1.0)),
                    theta_edges[col],
                    theta_edges[col + 1],
                )
                canvas.create_polygon(points, fill="", outline="#f97316", width=3, tags="hover")
        elif key == "timeline":
            if display_bin is not None:
                bin_idx = int(display_bin)
                y_start_t, _y_end_t, x_idx_t, _x_end_t = cell
                layout = self._timeline_cells_by_bin.get(bin_idx)
                if layout is not None:
                    y_groups = layout.get("y_groups") or self._display_y_groups()
                    display_y = next((idx for idx, (start, end) in enumerate(y_groups) if start <= y_start_t <= end), 0)
                    x_groups = layout.get("x_groups") or self._x_groups()
                    group_idx = next((idx for idx, (start, end) in enumerate(x_groups) if start <= x_idx_t <= end), 0)
                    x0 = float(layout["x0"])
                    y0 = float(layout["y0"])
                    cell_x = float(layout["cell"])
                    cell_y = float(layout.get("cell_y", cell_x))
                    if layout.get("geometry") == "polar":
                        polar = self._polar_cell_from_layout(
                            layout,
                            canvas.canvasx(event.x),
                            canvas.canvasy(event.y),
                        )
                        if polar is None:
                            self._draw_canvas_tooltip(canvas, event, tooltip_text)
                            return
                        ring_idx, polar_cell = polar
                        _polar_y_start, _polar_y_end, polar_x_start, _polar_x_end = polar_cell
                        x_groups = layout.get("x_groups") or self._x_groups()
                        column = next(
                            (
                                index
                                for index, (start, end) in enumerate(x_groups)
                                if start <= polar_x_start <= end
                            ),
                            0,
                        )
                        theta_edges = [math.radians(90 - angle) for angle in layout["angular_edges_deg"]]
                        points = self._polar_cell_points(
                            float(layout["cx"]),
                            float(layout["cy"]),
                            float(layout["scale"]),
                            INNER_BLANK_ROWS
                            + ring_idx * float(layout.get("ring_span", 1.0)),
                            INNER_BLANK_ROWS
                            + (ring_idx + 1) * float(layout.get("ring_span", 1.0)),
                            theta_edges[column],
                            theta_edges[column + 1],
                        )
                        canvas.create_polygon(
                            points,
                            fill="",
                            outline="#f97316",
                            width=2,
                            tags="hover",
                        )
                    else:
                        x = x0 + group_idx * cell_x
                        y = y0 + display_y * cell_y
                        canvas.create_rectangle(
                            x,
                            y,
                            x + cell_x,
                            y + cell_y,
                            outline="#f97316",
                            width=2,
                            tags="hover",
                        )
        self._draw_canvas_tooltip(canvas, event, tooltip_text)

    def _draw_canvas_tooltip(
        self,
        canvas: tk.Canvas,
        event: tk.Event,
        text: str,
    ) -> None:
        line_count = max(1, len(text.splitlines()))
        pad = 8
        event_x = canvas.canvasx(event.x)
        event_y = canvas.canvasy(event.y)
        x = event_x + 14
        y = event_y + 14
        width = 190
        height = 22 + 15 * (line_count - 1) + pad
        canvas_w = canvas.winfo_width()
        canvas_h = canvas.winfo_height()
        view_left = canvas.canvasx(0)
        view_right = canvas.canvasx(canvas_w)
        view_top = canvas.canvasy(0)
        view_bottom = canvas.canvasy(canvas_h)
        if x + width > view_right - 8:
            x = event_x - width - 14
        if x < view_left + 8:
            x = view_left + 8
        if y + height > view_bottom - 8:
            y = event_y - height - 14
        if y < view_top + 8:
            y = view_top + 8
        canvas.create_rectangle(x, y, x + width, y + height, fill="#111827", outline="#111827", tags="hover")
        canvas.create_text(x + pad, y + pad, anchor="nw", text=text, fill="#f8fafc", font=("TkDefaultFont", 10), tags="hover")

    def _cancel_document_reload(self) -> None:
        was_active = self._reload_active
        self._reload_generation += 1
        if self._reload_cancel_event is not None:
            self._reload_cancel_event.set()
        if self._reload_after is not None:
            self.after_cancel(self._reload_after)
            self._reload_after = None
        candidate = self._reload_candidate
        if candidate is not None and candidate is not getattr(self, "data", None):
            candidate.close()
        self._reload_candidate = None
        self._reload_companions = None
        self._reload_companions_installed = False
        self._reload_unit_count = 0
        self._reload_previous = None
        self._reload_active = False
        self._reload_loading_stage = None
        if was_active:
            self.reload_progress.stop()
            self._loading_progress_mode = None
            self.reload_frame.grid_remove()
        self._sync_loading_progress()

    def _reload_current_document(self, _event=None) -> str:
        if not self._viewer_ready or self._reload_active:
            return "break"
        self._cancel_document_reload()
        self._reload_active = True
        self._reload_previous = self.data
        self._stop_unit_cache()
        self.unit_cache_frame.grid_remove()
        # Invalidate outstanding companion reads; keep their displayed data
        # until the replacement files have been fully parsed.
        self._optional_autoload_generation += 1
        self._optional_loading_stage = None
        for name in ("_optional_autoload_after", "_optional_poll_after"):
            pending = getattr(self, name)
            if pending is not None:
                self.after_cancel(pending)
                setattr(self, name, None)
        self._waveform_generation += 1
        self._waveform_pending_request = None
        self._waveform_loading_key = None
        request = ReloadRequest(
            generation=self._reload_generation,
            path=self.data.path,
            preferred_unit_id=self._selected_unit_id_value(),
            tuning_path=self.tuning_curve_data.path if self.tuning_curve_data is not None else None,
            probe_geometry=self.probe_geometry,
            load_tuning=self.show_tuning_curve_var.get() and self.settings.auto_load_tuning_curve,
            load_probe=self.show_probe_layout_var.get() and self.settings.auto_load_probe_layout,
            load_waveform=self.show_waveform_var.get(),
            tuning_session=self.settings.tuning_curve_session,
            waveform_channel_mode=self.waveform_channel_mode_var.get(),
            result_layout_pattern=self.settings.rf_result_layout_pattern,
        )
        self._reload_request = request
        self._reload_cancel_event = threading.Event()
        self._reload_loading_stage = "rf"
        self._sync_loading_progress()
        self.export_toolbar_button.state(["disabled"])
        threading.Thread(
            target=reload_document,
            args=(request, self._reload_result_queue),
            kwargs={"cancelled": self._reload_cancel_event.is_set},
            name=f"rfmap-reload-{request.generation}", daemon=True,
        ).start()
        self._reload_after = self.after(30, self._poll_document_reload)
        return "break"

    def _install_reloaded_document(self, data: RFMappingData, *, progressive: bool = False) -> None:
        previous = self.data
        self.data = data
        self._refresh_file_labels()
        self.results_pane.data = data
        previous.close()
        self._base_bin_cache = None
        self._time_groups_cache = None
        self._timeline_preview_cache_key = None
        self._timeline_preview_images = {}
        self._probe_static_signature = None
        self._unit_cache_waiting = False
        selected = self._selected_unit_id_value()
        if selected not in data.unit_pool:
            selected = self._next_union_unit_id(data.unit_pool, selected)
        self._set_selected_unit_id(selected)
        self.value_mode_combo.configure(values=tuple(
            mode for mode in VALUE_MODES if data.supports_value_mode(mode)
        ))
        if not data.supports_value_mode(self.value_mode_var.get()):
            self.value_mode_var.set(VALUE_MODE_COUNT)
        self.time_res_spin.configure(from_=self._base_bin_ms(), to=self._total_time_ms(), increment=self._base_bin_ms())
        self.x_bins_spin.configure(to=data.n_x)
        self.y_bins_spin.configure(to=data.n_y)
        self._normalize_control_values()
        if progressive:
            self._update_all()

    def _apply_reloaded_companions(self, result) -> None:
        request = self._reload_request
        self.data.retain_previous_companions(
            self._reload_previous, tuning="tuning" not in result.loaded,
            probe="probe" not in result.loaded, waveform="waveform" not in result.loaded,
        )
        if result.tuning_data is not None:
            self.tuning_curve_data = result.tuning_data
            self._tuning_curve_candidate = result.tuning_data.path
            self._tuning_curve_error = None
            self._tuning_processed_cache = None
            self._tuning_scale_cache = None
        if result.probe_geometry is not None:
            self.probe_geometry = result.probe_geometry
            self._probe_static_signature = None
        if result.waveform_payload is not None:
            self._waveform_generation += 1
            requested_key = (request.preferred_unit_id, request.waveform_channel_mode)
            current_key = (self._selected_unit_id_value(), self.waveform_channel_mode_var.get())
            if requested_key == current_key:
                self.waveform_payload = result.waveform_payload
                self._waveform_payload_key = requested_key
                self._waveform_loading_key = None
                self._waveform_error = None
                self._waveform_error_key = None
            else:
                # Navigation can change while the file is read. Keep that
                # unit's displayed waveform until its fresh payload arrives.
                self._waveform_loading_key = current_key
                self._waveform_pending_request = (self._waveform_generation, self.data, current_key)
                self._start_waveform_load()
                self._schedule_waveform_result_poll()
        if (result.result_cache is not None
                and result.result_cache.source.layout_pattern == self.settings.rf_result_layout_pattern):
            source = result.result_cache.source
            previous = self.results_pane.source
            same_grid = all(
                getattr(source, field) == getattr(previous, field)
                for field in ("x_positions", "y_positions", "time_bin_edges")
            )
            if "results" in result.loaded or "results" in result.missing or not same_grid:
                self.results_pane.source = source
                self.results_pane.cache = result.result_cache
        elif result.result_cache is not None:
            # Settings can change during a read. Rebuild against the replacement
            # RF grid with the current rule instead of retaining the old source.
            self.results_pane.set_document(self.data)
        self._sync_sidebar_companions()
        self._sync_tuning_collapsed_state(schedule_redraw=False)
        self._update_all()

    def _poll_document_reload(self) -> None:
        self._reload_after = None
        error = None
        while True:
            try:
                event = self._reload_result_queue.get_nowait()
            except queue.Empty:
                break
            if event.generation != self._reload_generation:
                if event.stage == "rf" and event.data is not self.data:
                    event.data.close()
                continue
            if event.stage == "rf":
                self._reload_candidate = event.data
                if event.data.unit_archive is not None and event.data.retain_previous_units(self.data):
                    self._install_reloaded_document(event.data, progressive=True)
            elif event.stage == "progress":
                self._reload_loading_stage = event.loading
            elif event.stage == "complete":
                self._reload_companions = event
                self._reload_loading_stage = None
            elif event.stage == "error":
                error = "; ".join(event.errors.values())
        candidate = self._reload_candidate
        complete = self._reload_companions
        archive = candidate.unit_archive if candidate is not None else None
        ready = candidate is not None and (archive is None or archive.cache_count == candidate.n_units)
        if archive is not None:
            if archive.error is not None:
                error = archive.error[1]
            refreshed = candidate.refresh_reloaded_units() if candidate is self.data else False
            if candidate is self.data and (refreshed or archive.cache_count != self._reload_unit_count):
                self._reload_unit_count = archive.cache_count
                self._timeline_preview_cache_key = None
                self._unit_cache_waiting = False
                self._update_all()
        if error is not None:
            self._cancel_document_reload()
            self.status_label.configure(text=f"Reload stopped: {error} — reload again to retry.")
            self.export_toolbar_button.state(["disabled"] if self.data.unit_archive is not None and self.data.unit_archive.cache_count < self.data.n_units else ["!disabled"])
            return
        if ready and complete is not None:
            if candidate is not self.data:
                self._install_reloaded_document(candidate)
            candidate.refresh_reloaded_units()
            candidate.release_previous_units()
            if not self._reload_companions_installed:
                self._apply_reloaded_companions(complete)
            self._reload_active = False
            self._reload_candidate = None
            self._reload_companions = None
            self._reload_previous = None
            self._reload_loading_stage = None
            self._sync_loading_progress()
            self.export_toolbar_button.state(["!disabled"])
            notes = []
            if complete.errors:
                notes.append("kept previous companion data: " + "; ".join(complete.errors.values()))
            if complete.missing:
                notes.append("missing: " + ", ".join(sorted(complete.missing)))
            self.status_label.configure(text="Reloaded; " + "; ".join(notes) if notes
                                        else "Reloaded current document and companions.")
            self._workspace_documents_changed("ready")
            return
        # Companion files are replaced together only after their full read.
        if complete is not None and candidate is self.data and not self._reload_companions_installed:
            self._apply_reloaded_companions(complete)
            self._reload_companions_installed = True
        self._sync_loading_progress()
        if not self._quitting:
            self._reload_after = self.after(60, self._poll_document_reload)

    def _load_json_path(self, path: Path) -> None:
        try:
            data = RFMappingData(path)
        except Exception as exc:
            messagebox.showerror("Could not load RF map", str(exc))
            return
        if not self._confirm_adn_close():
            data.close()
            return
        self._cancel_document_reload()
        if self._adn_window is not None and self._adn_window.winfo_exists():
            self._adn_window.destroy()
        self._adn_window = None
        self.only_adn_var.set(False)
        self.adn_unit_ids = set()
        self.roi_name = remembered_roi(data.path, self._app_root._rfm_settings_path.with_name("roi-name.json"))
        self._adn_path = adn_selection_path(data.path, self.roi_name)
        self._view_menu.entryconfigure(self._roi_menu_index, label=f"Only ROI · {self.roi_name}")
        self._stop_unit_cache()
        self.data.close()
        self.data = data
        self.settings = self._app_root._rfm_settings
        self.results_pane.layout_pattern = self.settings.rf_result_layout_pattern
        self.results_pane.set_document(data)
        self.value_mode_combo.configure(values=tuple(
            mode for mode in VALUE_MODES if data.supports_value_mode(mode)
        ))
        self.document_path = data.path
        self.document_title = f"{data.path.name} — RF Map Viewer"
        self.workspace.refresh()
        self.unit_idx.set(0)
        self._selected_unit_id = self.data.unit_pool[0]
        self._last_supported_unit_id = self.data.unit_pool[0]
        self.bin_var.set(0)
        self.range_start_var.set(0)
        self.time_res_ms_var.set(
            format_ms(max(self._base_bin_ms(), self.settings.rf_time_resolution_ms))
        )
        self._last_time_group_count = self.data.n_bins
        self._last_time_groups = [(index, index) for index in range(self.data.n_bins)]
        self.range_end_var.set(self._time_group_count() - 1)
        plot_start_ms, plot_end_ms = self._default_plot_time_bounds_ms()
        self.range_start_ms_var.set(format_ms(plot_start_ms))
        self.range_end_ms_var.set(format_ms(plot_end_ms))
        self._reset_rf_window_defaults()
        value_mode = self.settings.rf_value_mode
        self.value_mode_var.set(
            value_mode if self.data.supports_value_mode(value_mode) else VALUE_MODE_COUNT
        )
        self.flip_y_var.set(self.settings.rf_flip_y)
        self.palette_var.set(self.settings.rf_palette)
        self.polar_radius_var.set(self.settings.rf_polar_radius)
        self.polar_layout_var.set(self.settings.rf_polar_layout)
        self.rf_result_overlay_enabled_var.set(self.settings.rf_result_overlay_enabled)
        self._sync_rf_overlay_checks()
        self.rgb_mode_var.set(self.settings.rf_rgb_mode)
        self.smooth_radius_var.set(self.settings.rf_smooth_radius)
        self.show_probe_layout_var.set(self.settings.show_probe_layout)
        self.show_tuning_curve_var.set(self.settings.show_tuning_curve)
        self.show_waveform_var.set(self.settings.show_waveform)
        self.tuning_plot_mode_var.set(self.settings.tuning_plot_mode)
        self.tuning_layout_var.set(self.settings.tuning_layout)
        self.tuning_display_bins_var.set(self.settings.tuning_display_bins)
        self.tuning_smoothing_var.set(self.settings.tuning_smoothing)
        self.tuning_smooth_sigma_var.set(self.settings.tuning_smooth_sigma)
        self.tuning_compare_scale_var.set(self.settings.tuning_compare_scale)
        self.waveform_channel_mode_var.set(self.settings.waveform_channel_mode)
        self.selected_cell = None
        self.hover_cell = None
        self._hover_signature = None
        self._hover_tooltip_text = ""
        self._timeline_preview_cache_key = None
        self._timeline_preview_images = {}
        self._timeline_preview_high = 1.0
        self._timeline_cells = []
        self._timeline_cells_by_bin = {}
        self._timeline_range_anchor = None
        self._timeline_scroll_fraction = 0.0
        self.probe_geometry = None
        self.tuning_curve_data = None
        self._sidebar_auto_visibility = True
        self._tuning_auto_visibility = True
        self._sidebar_companion_state = None
        self._tuning_curve_error = None
        self._tuning_curve_candidate = None
        self._tuning_processed_cache = None
        self._tuning_scale_cache = None
        self.spatial_region = None
        self._probe_drag_start = None
        self._probe_drag_end = None
        self._probe_press_canvas = None
        self._probe_drag_moved = False
        self._probe_canvas_transform = None
        self._probe_static_signature = None
        self._probe_hit_points = []
        self._waveform_generation += 1
        self.waveform_payload = None
        self._waveform_payload_key = None
        self._waveform_loading_key = None
        self._waveform_error = None
        self._waveform_error_key = None
        self._sync_time_control_ranges()
        self.time_res_spin.configure(from_=self._base_bin_ms(), to=self._total_time_ms(), increment=self._base_bin_ms())
        self.x_bins_var.set(min(self.data.n_x, self.settings.rf_x_bins or self.data.n_x))
        self.y_bins_var.set(min(self.data.n_y, self.settings.rf_y_bins or self.data.n_y))
        self.x_bins_spin.configure(to=self.data.n_x)
        self.y_bins_spin.configure(to=self.data.n_y)
        self._sync_optional_view_visibility(redraw=False)
        self._sync_tab_visibility()
        self._select_tab_key(self.settings.default_viewer_tab)
        self._sync_json_menu()
        self._sync_unit_combo()
        self._update_all()
        self._workspace_documents_changed("ready")
        self._schedule_optional_autoload()
        self._start_unit_cache()

    def _open_figure_exporter(self) -> None:
        if self._reload_active:
            self.status_label.configure(text="Figures will be available when reloading finishes.")
            return
        if self._active_tab_key() == "results":
            messagebox.showinfo("Saved RF results", "Switch to RF to export response figures.", parent=self)
            return
        archive = self.data.unit_archive
        if archive is not None and archive.cache_count < self.data.n_units:
            self.status_label.configure(text="Figures will be available when all units finish loading.")
            return
        existing = self._figure_export_window
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except tk.TclError:
                pass
        if not self._exportable_unit_ids():
            messagebox.showinfo(
                "No visible units",
                "No units pass the current unit filters. Adjust the probe region, ROI selection, or the RF-bin filter before exporting.",
                parent=self,
            )
            return
        self._figure_export_window = FigureExportWindow(self)

    def _export_current_matrix(self) -> None:
        archive = self.data.unit_archive
        if self._reload_active or (archive is not None and archive.cache_count < self.data.n_units):
            self.status_label.configure(text="Export will be available when reloading finishes.")
            return
        if self._active_tab_key() == "results":
            messagebox.showinfo(
                "Saved RF results",
                "Switch to RF to export the response matrix.",
                parent=self,
            )
            return
        if self._selected_local_unit_index() is None:
            messagebox.showinfo(
                "Unit unavailable",
                f"Cluster {self._selected_unit_id_value()} is not available in this session.",
                parent=self,
            )
            return
        matrix, x_groups, y_groups = self._prepare_rf_plot_matrix()
        export_space = "displayed"

        range_start, range_end = self._plot_range_group_indices()
        range_start_ms, range_end_ms = self._selected_time_bounds_ms()
        subtract_range = self._rf_subtraction_range()
        subtract_start_ms = (
            self.data.time_bin_edges[subtract_range[0]] * 1000.0
            if subtract_range is not None else ""
        )
        subtract_end_ms = (
            self.data.time_bin_edges[subtract_range[1] + 1] * 1000.0
            if subtract_range is not None else ""
        )
        value_mode = self.value_mode_var.get()
        path = filedialog.asksaveasfilename(
            parent=self,
            title=f"Export {export_space} RF matrix",
            defaultextension=".csv",
            filetypes=(("CSV files", "*.csv"), ("All files", "*.*")),
            initialfile=(
                f"unit_{self.unit_idx.get():03d}_cluster_{self.data.cluster_id(self.unit_idx.get())}_"
                f"{value_mode_slug(value_mode)}_displayed.csv"
            ),
        )
        if not path:
            return
        try:
            def write_export(writer: csv.writer) -> None:
                writer.writerow(
                    [
                        "unit_index",
                        "cluster_id",
                        "y_index_0based",
                        "y_index_matlab",
                        "y_position",
                        "x_index_0based",
                        "x_index_matlab",
                        "x_position",
                        "value",
                        "value_mode",
                        "value_unit",
                        "occupancy_time_sec_min",
                        "occupancy_time_sec_max",
                        "mode",
                        "display_y_index_0based",
                        "source_y_start_0based",
                        "source_y_end_0based",
                        "source_y_start_matlab",
                        "source_y_end_matlab",
                        "y_position_start",
                        "y_position_end",
                        "display_x_index_0based",
                        "source_x_start_0based",
                        "source_x_end_0based",
                        "source_x_start_matlab",
                        "source_x_end_matlab",
                        "x_position_start",
                        "x_position_end",
                        "export_space",
                        "time_resolution_ms",
                        "rf_range_start_group_0based",
                        "rf_range_end_group_0based",
                        "rf_range_start_ms",
                        "rf_range_end_ms",
                        "display_x_bins",
                        "display_y_bins",
                        "smooth_radius",
                        "flip_y",
                        "palette",
                        "source_json",
                        "rf_window_operation",
                        "rf_subtract_start_ms",
                        "rf_subtract_end_ms",
                    ]
                )
                for display_y, (y_start, y_end) in enumerate(y_groups):
                    for display_x, (x_start, x_end) in enumerate(x_groups):
                        occupancy_times = [
                            self.data.occupancy_time_s[y_idx][x_idx]
                            for y_idx in range(y_start, y_end + 1)
                            for x_idx in range(x_start, x_end + 1)
                        ]
                        writer.writerow(
                            [
                                self.unit_idx.get(),
                                self.data.cluster_id(self.unit_idx.get()),
                                y_start,
                                y_start + 1,
                                (self.data.y_positions[y_start] + self.data.y_positions[y_end]) / 2.0,
                                x_start,
                                x_start + 1,
                                (self.data.x_positions[x_start] + self.data.x_positions[x_end]) / 2.0,
                                matrix[display_y][display_x],
                                value_mode,
                                value_mode_unit(value_mode),
                                min(occupancy_times) if occupancy_times else "",
                                max(occupancy_times) if occupancy_times else "",
                                self._current_matrix_label(),
                                display_y,
                                y_start,
                                y_end,
                                y_start + 1,
                                y_end + 1,
                                self.data.y_positions[y_start],
                                self.data.y_positions[y_end],
                                display_x,
                                x_start,
                                x_end,
                                x_start + 1,
                                x_end + 1,
                                self.data.x_positions[x_start],
                                self.data.x_positions[x_end],
                                export_space,
                                format_ms(self._time_group_size() * self._base_bin_ms()),
                                range_start,
                                range_end,
                                range_start_ms,
                                range_end_ms,
                                self._x_target_bins(),
                                self._y_target_bins(),
                                self._smooth_radius(),
                                self.flip_y_var.get(),
                                self.palette_var.get(),
                                self.data.path,
                                "A - B" if subtract_range is not None else "sum",
                                subtract_start_ms,
                                subtract_end_ms,
                            ]
                        )

            def protect_inputs() -> None:
                target = Path(path).expanduser()
                try:
                    info = target.stat()
                except FileNotFoundError:
                    info = None
                store = self.data._waveform_store
                identities = (
                    self.data.source_identity, self.data._hd_tuning_identity,
                    *self.data._probe_file_identities, *self.data._waveform_file_identities,
                    *(store.loaded_input_identities if store is not None else ()),
                )
                resolved_target = target.resolve()
                if any(item is not None and (
                    item.path == resolved_target or (info is not None and (item.device, item.inode) == (info.st_dev, info.st_ino))
                ) for item in identities):
                    raise ValueError("Choose a CSV destination different from the loaded recording inputs.")

            protect_inputs()
            _atomic_write_csv(path, write_export, before_publish=protect_inputs)
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))
            return
        messagebox.showinfo("Export complete", f"Wrote {export_space} matrix to {path}")


def run_self_test(path: Path, *, isolated: bool = False) -> None:
    data = RFMappingData(path, isolated=isolated)
    assert data.size == (data.n_units, data.n_y, data.n_x, data.n_bins)
    assert len(data.unit_pool) == data.n_units
    assert len(data.time_bin_edges) == data.n_bins + 1
    assert data.display_y_indices(True)[0] == data.n_y - 1
    assert data.display_y_indices(True)[-1] == 0

    unit_idx = 0
    y_idx = 0
    x_idx = 0
    hist = [float(v) for v in data.counts[unit_idx][y_idx][x_idx]]
    metrics = data.metrics(unit_idx)
    assert abs(metrics.total[y_idx][x_idx] - sum(hist)) < 1e-9
    assert abs(metrics.peak[y_idx][x_idx] - (max(hist) if hist else 0.0)) < 1e-9
    if sum(hist) > 0:
        expected_bin = max(range(data.n_bins), key=lambda i: hist[i])
        assert metrics.peak_bin[y_idx][x_idx] == expected_bin
        assert metrics.delay_ms[y_idx][x_idx] == data.bin_center_ms(expected_bin)
    else:
        assert metrics.peak_bin[y_idx][x_idx] is None
        assert metrics.delay_ms[y_idx][x_idx] is None

    total = data.aggregate_matrix(unit_idx, "Total", 0, 0, data.n_bins - 1)
    peak = data.aggregate_matrix(unit_idx, "Peak", 0, 0, data.n_bins - 1)
    one_bin = data.aggregate_matrix(unit_idx, "Bin", 0, 0, data.n_bins - 1)
    test_range_end = min(4, data.n_bins - 1)
    range_sum = data.aggregate_matrix(unit_idx, "Range sum", 0, 0, test_range_end)
    assert total[y_idx][x_idx] == sum(hist)
    assert peak[y_idx][x_idx] == (max(hist) if hist else 0.0)
    assert one_bin[y_idx][x_idx] == hist[0]
    assert range_sum[y_idx][x_idx] == sum(hist[: test_range_end + 1])
    count_response = data.response_matrix(unit_idx, 0, test_range_end, VALUE_MODE_COUNT)
    if data.occupancy_time_s[y_idx][x_idx] <= 0:
        assert count_response[y_idx][x_idx] is None
    else:
        assert count_response[y_idx][x_idx] == range_sum[y_idx][x_idx]
    occupancy_time_s = data.occupancy_time_s[y_idx][x_idx]
    if occupancy_time_s > 0 and data.supports_value_mode(VALUE_MODE_RATE):
        exposure = data.presentation_counts[y_idx][x_idx] * data.time_span_seconds(0, test_range_end)
        expected_rate = sum(hist[: test_range_end + 1]) / exposure if exposure > 0 else None
        firing_rate = data.response_value(
            unit_idx, y_idx, x_idx, 0, test_range_end, VALUE_MODE_RATE
        )
        if expected_rate is None:
            assert firing_rate is None
        else:
            assert firing_rate is not None
            assert abs(firing_rate - expected_rate) < 1e-9
    assert 0.0 <= metrics.entropy[y_idx][x_idx] <= 1.0
    inferred_total_deg = data.infer_total_deg()
    assert inferred_total_deg is None or 0 < inferred_total_deg <= 360
    hd_angles, hd_rates = processed_tuning_curve(
        tuple(float(index % 17) for index in range(HD_RAW_BIN_COUNT)),
        DEFAULT_HD_DISPLAY_BINS,
        smoothing=True,
        sigma=DEFAULT_HD_SMOOTH_SIGMA,
    )
    assert len(hd_angles) == DEFAULT_HD_DISPLAY_BINS
    assert len(hd_rates) == DEFAULT_HD_DISPLAY_BINS
    assert all(math.isfinite(value) and value >= 0.0 for value in hd_rates)
    _cli_print(
        "self-test passed:",
        f"{data.n_units} units, {data.n_y} y, {data.n_x} x, {data.n_bins} bins",
        "occupancy metadata: yes",
    )


def run_tkdnd_self_test() -> None:
    """Verify packaged TkDND, saved-results controls and Matplotlib/Tk runtime."""

    if not TK_AVAILABLE:
        raise RuntimeError("tkinter is not available")
    try:
        from tkinterdnd2 import TkinterDnD
    except (ImportError, ModuleNotFoundError) as exc:
        raise RuntimeError("tkinterdnd2 is not available") from exc

    root = TkinterDnD.Tk()
    try:
        root.withdraw()
        version = TkinterDnD.require(root)
        results = RFResultsPane(root)
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        figure = Figure(facecolor="white")
        figure.text(.5, .5, "RF Results", ha="center", color="black")
        canvas = FigureCanvasTkAgg(figure, master=results)
        canvas.draw()
        root.update_idletasks()
        canvas.get_tk_widget().destroy()
        results.destroy()
    finally:
        root.destroy()
    _cli_print(f"TkDND self-test passed: {version}")
    _cli_print("RF Results TkAgg self-test passed")


def run_macos_addons_view_self_test(items: dict) -> None:
    """Verify the frozen AppKit view resolves on Tk's native window and dispatches an action."""
    import AppKit
    from rfmapping_viewer.macos_addons import NativeAddonsView
    from rfmapping_viewer.macos_updates import MacUpdatePanel

    root = tk.Tk()
    observed = []

    def record(action):
        observed.append(action)
        root.after_idle(root.quit)

    def press(button, expected):
        observed.clear()
        timeout = root.after(3000, root.quit)
        # Cocoa delivers a real button press while Tcl owns the main thread.
        button.performSelector_withObject_afterDelay_("performClick:", None, 0.05)
        try:
            root.mainloop()
        finally:
            root.after_cancel(timeout)
        if observed != [expected]:
            raise RuntimeError(f"The packaged button did not dispatch {expected!r} on Tk's event loop.")

    try:
        root.withdraw()
        host = tk.Toplevel(root)
        host.geometry("610x305")
        host.update_idletasks()
        view = NativeAddonsView(host, lambda: None, record, lambda item: None)
        try:
            view.update(items, {}, False, "")
            root.update_idletasks()
            if (view.content.window() != view.window or view.window.toolbar() != view.toolbar
                    or set(view.rows) != set(items)):
                raise RuntimeError("The packaged native Add-ons window is missing its toolbar or rows.")
            for key in items:
                button = view.buttons[key, "get"]
                button.scrollRectToVisible_(button.bounds())
                root.update_idletasks()
                center = (AppKit.NSMidX(button.bounds()), AppKit.NSMidY(button.bounds()))
                content = view.window.contentView()
                hit = content.hitTest_(button.convertPoint_toView_(center, content.superview()))
                if hit != button and (hit is None or not hit.isDescendantOf_(button)):
                    raise RuntimeError(f"The packaged Get button for {key} cannot receive clicks.")
                press(button, key)
        finally:
            view.detach()
        host.destroy()
        prompt = MacUpdatePanel(root, "1.2.3", False, lambda: record("now"),
                                lambda: None, lambda: None, lambda: None)
        try:
            root.update()
            primary = prompt.buttons["now"]
            if prompt.icon.image() is None or primary.cell() != prompt.native_window.defaultButtonCell():
                raise RuntimeError("The frozen software update prompt is missing its icon or default action.")
            press(primary, "now")
        finally:
            prompt.destroy()
    finally:
        root.destroy()
    _cli_print("Native AppKit Add-ons self-test passed")
    _cli_print("Native software update prompt self-test passed")


def run_workspace_addons_self_test(store: AddonStore, fixture: Path | None) -> None:
    from unittest.mock import patch

    items = [item for item in store.installed().values() if "workspace" in item.contributes]
    if not items:
        return
    settings_path = store.root.parent / "settings.json"
    save_viewer_settings(ViewerSettings(auto_update=False, rf_filter_units_with_zero_bins=False), settings_path)
    with (patch.object(sys.modules[__name__], "viewer_settings_path", return_value=settings_path),
          patch.object(sys.modules[__name__], "record_recent_document")):
        first = RFMViewer(RFMappingData(fixture) if fixture else None)
        application = first._app_root._rfm_application
        try:
            application.addons_changed()
            for item in items:
                session = application.addon_runtime._sessions[item.id][1]
                hooks = ["event", "navigation_units", "close"]
                if "command" in item.contributes:
                    hooks.extend(("toolbar_action", "open_tool"))
                for hook in hooks:
                    if not callable(getattr(session, hook, None)):
                        raise RuntimeError(f"Missing workspace hook {hook} in {item.name}")

            if fixture is not None and "window_sync" in store.installed():
                sync = store.installed()["window_sync"]
                package = (store.root / sync.id / sync.asset).read_bytes()
                store.remove(sync)
                application.addons_changed()
                second = RFMViewer(RFMappingData(fixture), master=first._app_root)
                first._cycle_palette()
                if first.palette_var.get() == second.palette_var.get():
                    raise RuntimeError("Basic sync should start off.")
                first.basic_sync_button.invoke()
                third = RFMViewer(RFMappingData(fixture), master=first._app_root)
                first.update()
                if not first.palette_var.get() == second.palette_var.get() == third.palette_var.get():
                    raise RuntimeError("Basic sync did not include an RF window opened after activation.")

                store.install(sync, package)
                application.addons_changed()
                first.workspace.select(first)
                picker = application.open_addon("window_sync")
                picker.update()
                row = next(row for row, doc in picker.documents.items() if doc is second.workspace_document)
                picker.tree.selection_set(row)
                picker.update()
                picker.apply_button.invoke()
                before = third.palette_var.get()
                first._cycle_palette()
                first.update()
                if second.palette_var.get() != first.palette_var.get() or third.palette_var.get() != before:
                    raise RuntimeError("Grouped sync did not isolate the selected RF windows.")

                store.remove(sync)
                application.addons_changed()
                before = second.palette_var.get()
                first._cycle_palette()
                first.update()
                if second.palette_var.get() != before or not first.basic_sync_button.winfo_ismapped():
                    raise RuntimeError("Removing Window Sync did not restore the inactive basic sync button.")
                first.basic_sync_button.invoke()
                if not first.palette_var.get() == second.palette_var.get() == third.palette_var.get():
                    raise RuntimeError("Basic sync did not reconnect all three RF windows after uninstall.")
                first.basic_sync_button.invoke()
                _cli_print("Basic and grouped window sync self-test passed")

            if fixture is not None and "fast_switch" in store.installed():
                from shutil import copyfile
                workspace = first.workspace
                views = []
                for condition in ("ON", "OFF"):
                    path = store.root.parent / f"comparison_{condition}{fixture.suffix}"
                    copyfile(fixture, path)
                    views.append(RFMViewer(RFMappingData(path), master=first._app_root, workspace=workspace))
                on, off = views
                workspace.select(on)
                on.update()
                for source, target in ((on, off), (off, on)):
                    button = source.addon_toolbar_buttons["fast_switch"]
                    if button.instate(["disabled"]):
                        raise RuntimeError("The packaged Fast Switch command cannot compare the test RF pair.")
                    button.invoke()
                    source.update()
                    if workspace.active is not target or source._selected_unit_id != target._selected_unit_id:
                        raise RuntimeError("The packaged Fast Switch command did not switch the RF pair.")
        finally:
            application.quit()


def run_addon_self_test(catalog_dir: Path, fixture: Path | None = None) -> None:
    """Load the separate release archives with the frozen viewer's import machinery."""
    from tempfile import TemporaryDirectory
    from rfmapping_viewer.addons import Addon, CONTRIBUTION_HOOKS

    catalog_path = next(
        (path for filename in ("addons-v3.json", "addons-v2.json", "addons.json")
         if (path := catalog_dir / filename).is_file())
    )
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        store = AddonStore(root / "addons")
        for entry in catalog["addons"]:
            item = Addon.parse(entry)
            store.install(item, (catalog_dir / item.asset).read_bytes())
            module = store.module(item.id)
            for contribution in item.contributes:
                if contribution == "command" and "workspace" in item.contributes:
                    # A workspace tool shares the active session with its toolbar and event hooks.
                    continue
                hook = CONTRIBUTION_HOOKS[contribution]
                if not callable(getattr(module, hook, None)):
                    raise RuntimeError(f"Missing {hook} in {item.name}")
        if sys.platform == "darwin":
            run_macos_addons_view_self_test(store.installed())

        if "detect_rf" in store.installed():
            from importlib import import_module
            from RF.rflocate import asrfmap

            detector = import_module(store.module("detect_rf").__name__ + ".analysis")
            y, x = np.mgrid[-3:4, -3:4]
            counts = np.rint(100 + 200 * np.exp(-(x * x + y * y) / 2))
            raw = replace(asrfmap(counts), presentation_counts=np.full_like(counts, 100))
            field = detector.detect_gaussian_rf(raw)
            if not field.center_2d[0, 3, 3]:
                raise RuntimeError("The packaged Gaussian detector missed the synthetic RF center.")

        # Pynapple loads parts of its runtime lazily. Exercise a real pair on the frozen build.
        session = root / "synthetic_1"
        data = session / "data" / "probeA"
        sorting = session / "kilosort" / "ProbeA" / "kilosort_1"
        data.mkdir(parents=True)
        sorting.mkdir(parents=True)
        np.save(data / "adc_spike_time.npy", [0.10, 0.105, 0.20, 0.205, 0.30, 0.305])
        np.save(sorting / "spike_clusters.npy", [1, 2, 1, 2, 1, 2])
        analysis = store.module("ccg").analysis
        curve = analysis.compute_crosscorrelograms(session, "A", [1, 2])
        if not np.isclose(curve[(1, 2)].idxmax(), 0.005):
            raise RuntimeError("The packaged CCG returned an incorrect lag.")
        figure = analysis.make_crosscorrelogram_figure(curve, session, "A", 0.001, 0.05)
        image_path = root / "correlogram.png"
        figure.savefig(image_path, facecolor="white", transparent=False)
        from PIL import Image
        with Image.open(image_path) as rendered:
            if rendered.convert("RGB").getextrema()[0][0] >= 128:
                raise RuntimeError("The packaged CCG image contains no dark marks.")
        run_workspace_addons_self_test(store, fixture)


def run_figure_export_self_test(output_root: Path) -> None:
    """Exercise packaged PDF, directory-figure, and CSV publication paths."""

    if output_root.exists():
        if not output_root.is_dir() or any(output_root.iterdir()):
            raise RuntimeError("figure export self-test directory must be empty")
    else:
        output_root.mkdir(parents=True)
    page = ExportPage(
        "Self test",
        [
            PlotSpec(
                PlotKind.RF_CARTESIAN,
                [[0.0, 1.0], [2.0, 3.0]],
                options={"subtitle": "packaged publication smoke"},
            ),
            PlotSpec(
                PlotKind.WAVEFORM_LOCAL_AVERAGE,
                {
                    "matrix": [
                        [-1.0, -2.0, 0.0, 1.0],
                        [-2.0, -5.0, 2.0, 1.0],
                    ],
                    "times_ms": [-0.5, 0.0, 0.5, 1.0],
                    "time_edges_ms": [-0.75, -0.25, 0.25, 0.75, 1.25],
                    "channel_labels": ["ch 7", "ch 3"],
                    "best_channel_row": 1,
                },
                options={"subtitle": "same x column"},
            ),
        ],
    )
    png_destination = output_root / "figure-export-smoke"
    pdf_destination = output_root / "figure-export-smoke.pdf"
    png_result = export_figures(
        ExportPlan(FigureFormat.PNG, [1], [page], png_destination)
    )
    pdf_result = export_figures(
        ExportPlan(FigureFormat.PDF, [1], [page], pdf_destination)
    )
    csv_destination = output_root / "displayed-data-smoke.csv"

    def write_smoke_csv(writer: csv.writer) -> None:
        writer.writerow(["unit_id", "value"])
        writer.writerow([1, 3])

    _atomic_write_csv(csv_destination, write_smoke_csv)
    if (
        png_result.page_count != 1
        or not (png_destination / "manifest.json").is_file()
        or not png_result.files[0].is_file()
        or pdf_result.page_count != 1
        or not pdf_destination.read_bytes().startswith(b"%PDF-")
        or csv_destination.read_text(encoding="utf-8") != "unit_id,value\n1,3\n"
    ):
        raise RuntimeError("figure export self-test output verification failed")
    _cli_print(f"Figure export self-test passed: {output_root}")


def _cli_print(*values: object, error: bool = False) -> None:
    """Emit CLI diagnostics when the frozen executable has a console.

    PyInstaller's Windows ``--windowed`` bootloader intentionally exposes
    ``sys.stdout`` and ``sys.stderr`` as ``None``.  Release smoke tests still
    need their exit status to be meaningful, so a missing stream must not turn
    a successful (or deliberately failed) self-test into an unrelated
    ``AttributeError``.
    """

    stream = sys.stderr if error else sys.stdout
    if stream is not None:
        print(*values, file=stream)


WINDOWED_SMOKE_REPORT_ENV = "RF_MAPPING_WINDOWED_SMOKE_REPORT"


def _write_windowed_smoke_report(path: Path, payload: Mapping[str, object]) -> None:
    """Write diagnostics for a frozen ``--windowed`` release smoke run.

    A Windows noconsole executable shows an unhandled traceback in a modal
    bootloader dialog. Headless release runners cannot dismiss that dialog,
    so the packaging harness supplies an explicit report path and expects the
    entrypoint to convert failures into a non-zero exit with useful evidence.
    Normal interactive launches never set the environment variable and retain
    the regular exception behavior.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _run_main_entrypoint(argv: list[str] | None = None) -> int:
    """Run :func:`main`, optionally reporting a windowed release smoke result."""

    report_value = os.environ.get(WINDOWED_SMOKE_REPORT_ENV, "").strip()
    report_path = Path(report_value) if report_value else None
    effective_argv = list(sys.argv[1:] if argv is None else argv)
    if report_path is not None:
        _write_windowed_smoke_report(
            report_path,
            {
                "status": "started",
                "argv": effective_argv,
                "executable": sys.executable,
                "frozen": bool(getattr(sys, "frozen", False)),
            },
        )
    try:
        exit_code = int(main(effective_argv))
    except BaseException as exc:
        if report_path is None:
            raise
        _write_windowed_smoke_report(
            report_path,
            {
                "status": "error",
                "argv": effective_argv,
                "exceptionType": type(exc).__name__,
                "message": str(exc),
                "traceback": traceback.format_exc(),
            },
        )
        return 1
    if report_path is not None:
        _write_windowed_smoke_report(
            report_path,
            {
                "status": "success" if exit_code == 0 else "exit",
                "argv": effective_argv,
                "exitCode": exit_code,
            },
        )
    return exit_code


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Native GUI viewer for RF mapping data.")
    parser.add_argument(
        "json_path",
        nargs="?",
        default=None,
        help="Path to an RF .rfmap or JSON file. Omit it to open the file chooser.",
    )
    parser.add_argument("--utility", metavar="ID", help="Open an installed utility.")
    parser.add_argument("--rf", type=Path, help="RF document to use with the selected utility.")
    parser.add_argument("--probe", type=Path, help="Probe positions attached to the ROI utility.")
    parser.add_argument("--channels", type=Path, help="Channel geometry for --probe.")
    parser.add_argument("--tuning", type=Path, help="HD tuning curves attached to the ROI utility.")
    parser.add_argument("--self-test", action="store_true", help="Run data/model tests and exit.")
    parser.add_argument("--self-test-addons", type=Path, metavar="CATALOG_DIR",
                        help="Verify separately packaged release utilities in a temporary profile.")
    parser.add_argument(
        "--self-test-isolated",
        action="store_true",
        help="Run data/model tests through the spawned document loader and exit.",
    )
    parser.add_argument(
        "--self-test-dnd",
        action="store_true",
        help="Check the bundled TkDND and RF Results TkAgg runtimes, then exit.",
    )
    parser.add_argument(
        "--self-test-export",
        metavar="DIRECTORY",
        default=None,
        help="Write packaged PDF, PNG, and CSV smoke outputs, then exit.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.self_test_addons is not None:
        run_addon_self_test(args.self_test_addons, Path(args.json_path) if args.json_path else None)
        return 0
    if args.self_test_dnd:
        try:
            from rfmapping_viewer.addons import github_tls_context
            github_tls_context()
            run_tkdnd_self_test()
        except Exception as exc:
            _cli_print(f"TkDND self-test failed: {exc}", error=True)
            return 1
        return 0
    if args.self_test_export is not None:
        try:
            run_figure_export_self_test(Path(args.self_test_export).expanduser())
        except Exception as exc:
            _cli_print(f"Figure export self-test failed: {exc}", error=True)
            return 1
        return 0
    path: Path | None
    if args.rf is not None and (args.utility is None or args.json_path is not None):
        _cli_print("Use --rf with --utility and one RF document.", error=True)
        return 2
    if args.rf is not None or args.json_path is not None:
        path = Path(args.rf or args.json_path).expanduser()
        if not path.exists():
            _cli_print(f"RF mapping file not found: {path}", error=True)
            return 2
        if document_kind(path) != "rf":
            _cli_print(
                "A .tc or .probe companion needs an RF map; "
                "open a .rfmap or .json file first.",
                error=True,
            )
            return 2
    else:
        path = None
    if args.self_test or args.self_test_isolated:
        if path is None:
            flag = "--self-test-isolated" if args.self_test_isolated else "--self-test"
            _cli_print(f"{flag} requires an explicit RF mapping file", error=True)
            return 2
        assert path is not None
        run_self_test(path, isolated=args.self_test_isolated)
        return 0

    if not TK_AVAILABLE:
        _cli_print(
            "tkinter is not available in this Python; use a local Python with Tk to launch the GUI.",
            error=True,
        )
        return 1

    if any((args.probe, args.channels, args.tuning)) and (args.utility != "roi" or path is None):
        _cli_print("ROI companion arguments require --utility roi --rf PATH.", error=True)
        return 2
    if args.channels and not args.probe:
        _cli_print("--channels needs a --probe file.", error=True)
        return 2
    if args.utility:
        item = AddonStore(viewer_settings_path().parent / "addons").installed().get(args.utility)
        if item is None:
            _cli_print(f"Install the {args.utility} add-on before launching it.", error=True)
            return 2
        if args.utility == "roi" and path is None:
            _cli_print("ROI annotation needs an RF document.", error=True)
            return 2
        if "workspace" in item.contributes:
            # Keep the workspace available for commands that need additional open documents.
            app = RFMViewer(RFMappingData(path)) if path is not None else RFMViewer()
            app.after_idle(lambda: app._app_root._rfm_application.open_addon(args.utility))
            app.mainloop()
            return 0
        load_rf = path is not None and (args.utility == "roi" or "file_labels" in item.contributes)
        app = RFMViewer(RFMappingData(path)) if load_rf else RFMViewer()
        application = app._app_root._rfm_application
        application.utility_source = path
        app.withdraw()
        try:
            if args.probe and not app._load_probe_geometry_path(args.probe, channels=args.channels, redraw=False):
                return 1
            if args.tuning and not app._load_tuning_curve_path(args.tuning, redraw=False):
                return 1
            window = application.open_addon(args.utility)
            if window is None:
                return 1
            app.wait_window(window)
        finally:
            application.quit()
        return 0
    app = RFMViewer(startup_path=path) if path is not None else RFMViewer()
    app.mainloop()
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(_run_main_entrypoint())
