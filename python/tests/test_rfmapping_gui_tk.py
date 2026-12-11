import csv
import gc
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rfmapping_viewer.tuning_canvas import draw_tuning_line, draw_tuning_polar

import rfmapping_gui as gui
import rfmapping_viewer.companions as companions_module
import rfmapping_viewer.constants as constants_module
from rfmapping_viewer.display import palette_color
import rfmapping_viewer.export_inputs as export_inputs_module
import rfmapping_viewer.figure_composer as figure_composer_module
from addon_test_support import install_output_workspace
from addons.advanced_output import studio as studio_module
import rfmapping_viewer.rf_model as rf_model_module
import rfmapping_viewer.settings as settings_module
import rfmapping_viewer.settings_window as settings_window_module
import rfmapping_viewer.tk_support as tk_support_module
from addon_test_support import install_test_tools, install_window_sync, select_sync_partners
from gui_test_support import base_payload, current_rf_payload, tk_test_root, write_payload




def _tk_runtime_error() -> str | None:
    if not tk_support_module.TK_AVAILABLE:
        return "this Python was built without tkinter"
    try:
        root = tk_test_root()
        root.update_idletasks()
    except tk_support_module.tk.TclError as exc:
        return f"Tk could not create a root window: {exc}"
    return None


TK_RUNTIME_ERROR = _tk_runtime_error()


class TkRuntimeAvailabilityTests(unittest.TestCase):
    def test_tk_runtime_is_available_for_integration_tests(self) -> None:
        if TK_RUNTIME_ERROR is not None:
            self.fail(
                f"Tk integration tests are mandatory, but {TK_RUNTIME_ERROR}. "
                "Use a Python build with Tk; on headless Linux, run pytest under xvfb-run."
            )


@unittest.skipIf(TK_RUNTIME_ERROR is not None, TK_RUNTIME_ERROR or "Tk unavailable")
class TkViewerTests(unittest.TestCase):
    def _show_waveform_fixture(self) -> None:
        payload = {
            "matrix": [[-1.0, 1.0]],
            "times_ms": [-0.1, 0.1],
            "channel_labels": ["ch 1"],
            "best_channel_row": 0,
            "amplitude_limit_uv": 1.0,
            "max_ptp_uv": 2.0,
        }
        self.app.data.waveform_plot_payload = lambda *_args: payload
        self.app._waveform_generation += 1
        self.app._waveform_loading_key = None
        self.app._waveform_error = None
        self.app._waveform_error_key = None
        self.app.waveform_payload = payload
        self.app._waveform_payload_key = (
            self.app._selected_unit_id_value(), self.app.waveform_channel_mode_var.get(),
        )
        self.app._draw_waveform()

    def setUp(self) -> None:
        # macOS event tests simulate darwin on the remote Linux Tk runtime.
        self.recent_paths = []
        recent_list = mock.patch.object(gui, "list_recent_documents", side_effect=lambda: self.recent_paths)
        recent_record = mock.patch.object(gui, "record_recent_document")
        recent_clear = mock.patch.object(gui, "clear_recent_documents", side_effect=self.recent_paths.clear)
        recent_list.start()
        self.record_recent = recent_record.start()
        recent_clear.start()
        self.addCleanup(recent_list.stop)
        self.addCleanup(recent_record.stop)
        self.addCleanup(recent_clear.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        n_bins = 30
        payload = current_rf_payload({
            "unitsSpikeCounts": [
                [
                    [[(unit + x + y + bin_idx) % 4 for bin_idx in range(n_bins)] for x in range(3)]
                    for y in range(2)
                ]
                for unit in range(2)
            ],
            "unitsSpikeCountsSize": [2, 2, 3, n_bins],
            "unitPool": [7, 8],
            "xPositions": [-1, 0, 1],
            "yPositions": [-1, 1],
            "timeBinEdges": [index * 0.001 for index in range(n_bins + 1)],
        })
        path = Path(self.directory.name) / "viewer.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        settings_path = Path(self.directory.name) / "settings.json"
        install_test_tools(settings_path.parent, "ccg")
        lifecycle_platform = "darwin" if self._testMethodName in {
            "test_delayed_macos_document_open_never_opens_file_chooser",
            "test_macos_application_open_shows_nonmodal_welcome",
            "test_macos_application_open_does_not_interrupt_pending_document",
            "test_macos_close_all_shortcut_checks_every_export_before_closing",
        } else sys.platform
        with (
            mock.patch.object(gui, "viewer_settings_path", return_value=settings_path),
            mock.patch.object(gui.sys, "platform", lifecycle_platform),
        ):
            self.app = gui.RFMViewer(rf_model_module.RFMappingData(path))
        self.addCleanup(self._destroy_app)
        if self.app._optional_autoload_after is not None:
            self.app.after_cancel(self.app._optional_autoload_after)
            self.app._optional_autoload_after = None
            self.app._optional_autoload_generation += 1
        self.app.notebook.select(2)
        self.app.update()

    def test_spatial_controls_leave_companions_unchanged_and_reuse_temporal_data(self) -> None:
        self.app.notebook.select(1)
        self.app.update()
        self.app.smooth_radius_var.set(1)
        self.app._on_control_changed()
        with (
            mock.patch.object(self.app.data, "spatial_group_histograms_array", side_effect=AssertionError("recomputed temporal data")),
            mock.patch.object(self.app, "_draw_probe_canvas") as probe,
            mock.patch.object(self.app, "_draw_tuning_curve") as tuning,
            mock.patch.object(self.app, "_draw_waveform") as waveform,
            mock.patch.object(self.app, "_sync_unit_combo") as units,
        ):
            self.app.palette_var.set("Inferno")
            self.app.rgb_mode_var.set(True)
            self.app._on_control_changed()
            probe.assert_not_called()
            tuning.assert_not_called()
            waveform.assert_not_called()
            units.assert_not_called()
        with mock.patch.object(
            self.app.data, "spatial_group_histograms_array",
            wraps=self.app.data.spatial_group_histograms_array,
        ) as pooling:
            self.app._step_unit(1)
            self.assertEqual(pooling.call_count, 1)

    def test_combined_tabs_and_default_rf_sum_range(self) -> None:
        self.assertEqual(len(self.app.notebook.tabs()), 4)
        self.assertEqual(
            [self.app.notebook.tab(tab, "text") for tab in self.app.notebook.tabs()],
            ["RF", "Delay / RGB", "Timeline", "RF Results"],
        )
        self.assertEqual(float(self.app.range_start_ms_var.get()), 0.0)
        self.assertEqual(float(self.app.range_end_ms_var.get()), 30.0)

    def test_tab_visibility_persists_and_shortcuts_skip_hidden_pages(self) -> None:
        settings = replace(
            self.app.settings, visible_tabs=("delay", "results"),
            default_viewer_tab="results",
        )
        self.assertTrue(self.app._apply_viewer_settings(settings, persist=True, broadcast=True))
        self.app.update()
        self.assertEqual(self.app._active_tab_key(), "delay")
        self.app._select_tab(1)
        self.app.update()
        self.assertEqual(self.app._active_tab_key(), "results")
        self.assertTrue(self.app.plot_controls_frame.winfo_ismapped())
        for widget in (self.app.value_mode_combo, self.app.time_res_spin,
                       self.app.range_start_spin, self.app.range_end_spin,
                       self.app.smooth_spin):
            self.assertIn("disabled", widget.state())
        self.assertTrue(self.app.results_pane.controls.winfo_ismapped())
        self.app._select_tab_key("rf")
        self.assertEqual(self.app._active_tab_key(), "results")
        loaded = settings_module.load_viewer_settings(self.app._app_root._rfm_settings_path)
        self.assertEqual(loaded.visible_tabs, ("delay", "results"))
        other = self.app._open_json_window(self.app.data.path)
        self.addCleanup(other.destroy)
        other.update()
        self.assertEqual(other._active_tab_key(), "results")
        self.assertEqual(other.notebook.tab(next(
            tab for tab, key in other._tab_keys.items() if key == "rf"
        ), "state"), "hidden")

    def test_settings_reject_hiding_every_tab(self) -> None:
        window = settings_window_module.SettingsWindow(self.app)
        self.addCleanup(window.destroy)
        for variable in window.visible_tab_vars.values():
            variable.set(False)
        with self.assertRaisesRegex(settings_window_module.SettingsValidationError, "at least one"):
            window._validated_settings()
        window.visible_tab_vars["results"].set(True)
        settings = window._validated_settings()
        self.assertEqual(settings.visible_tabs, ("results",))
        self.assertEqual(settings.default_viewer_tab, "results")

    def test_legacy_file_without_presentations_opens_as_counts(self) -> None:
        payload = json.loads(self.app.data.path.read_text())
        payload.pop("stimulusPresentationCounts", None)
        legacy_path = self.app.data.path.with_name("legacy.json")
        legacy_path.write_text(json.dumps(payload))
        self.app._load_json_path(legacy_path)
        self.app.update()
        self.assertEqual(self.app.value_mode_var.get(), constants_module.VALUE_MODE_COUNT)
        self.assertEqual(tuple(self.app.value_mode_combo["values"]), (constants_module.VALUE_MODE_COUNT,))
        self.assertIn("Hz is unavailable", self.app.rate_notice_label.cget("text"))
        self.assertTrue(self.app.rate_notice_label.winfo_ismapped())

    def test_no_document_window_waits_for_an_explicit_open(self) -> None:
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value="") as dialog:
            chooser = gui.RFMViewer(master=self.app._app_root)
            self.addCleanup(chooser.destroy)
            deadline = time.monotonic() + 0.4
            while time.monotonic() < deadline:
                chooser.update()
                time.sleep(0.01)

            self.assertFalse(chooser._viewer_ready)
            self.assertIsNone(chooser._startup_after)
            self.assertIsNone(chooser.grab_current())
            self.assertEqual(chooser.title(), "RF Map Viewer")
            dialog.assert_not_called()
            chooser._startup_chooser_frame.open_button.invoke()
            dialog.assert_called_once()
            self.assertIsNotNone(chooser._startup_chooser_frame)

    def test_crosscorrelogram_menu_works_without_an_rf_document(self) -> None:
        chooser = gui.RFMViewer(master=self.app._app_root)
        self.addCleanup(chooser.destroy)
        chooser._cancel_startup_callback()
        utility = tk_support_module.tk.Toplevel(self.app._app_root)
        self.addCleanup(utility.destroy)
        with (
            mock.patch.object(gui.sys, "platform", "darwin"),
            mock.patch.object(
                self.app._app_root._rfm_application.addons.module("ccg"), "CrossCorrelogramWindow",
                return_value=utility,
            ) as constructor,
        ):
            chooser._build_startup_menu()
            menu = chooser._menu
            apple = menu.nametowidget(menu.entrycget(0, "menu"))
            self.assertEqual(apple.winfo_name(), "apple")
            self.assertEqual(apple.entrycget(0, "label"), "About RF Map Viewer")
            self.assertEqual(apple.entrycget(0, "command"), "::tk::mac::standardAboutPanel")
            utilities = apple.nametowidget(apple.entrycget("Utilities", "menu"))
            utilities.invoke("Cross-correlogram…")
            constructor.assert_called_once_with(
                self.app._app_root, session_dir=None, probe_name="A", unit_ids=(),
            )
            self.assertIs(self.app._app_root._rfm_crosscorrelogram_window, utility)

    def test_crosscorrelogram_uses_active_session_and_reuses_utility_window(self) -> None:
        utility = tk_support_module.tk.Toplevel(self.app._app_root)
        self.addCleanup(utility.destroy)
        session = Path(self.directory.name) / "260922_1"
        self.app.data.path = session / "data" / "rfmap" / "ProbeB.rfmap"
        self.app._set_selected_unit_id(8)
        with mock.patch.object(
            self.app._app_root._rfm_application.addons.module("ccg"), "CrossCorrelogramWindow",
            return_value=utility,
        ) as constructor:
            self.app._open_crosscorrelogram()
            self.app._open_crosscorrelogram()
        constructor.assert_called_once_with(
            self.app._app_root, session_dir=session, probe_name="B", unit_ids=(8,),
        )

    def test_crosscorrelogram_remains_usable_after_last_rf_window_closes(self) -> None:
        root = self.app._app_root
        self.addCleanup(self.app._quit_application)
        self.app._open_crosscorrelogram()
        utility = root._rfm_crosscorrelogram_window
        self.app._close_window()
        self.app = None
        root.update()

        self.assertEqual(root._rfm_viewer_windows, [])
        self.assertTrue(utility.winfo_exists())
        self.assertIsNone(utility.grab_current())
        utility.session_var.set("/a/session/folder")
        self.assertEqual(utility.session_entry.get(), "/a/session/folder")
        menu = utility.nametowidget(utility.cget("menu"))
        file_menu = menu.nametowidget(menu.entrycget("File", "menu"))
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value=""):
            file_menu.invoke("Open RF Map…")
        root.update()
        welcome = root._rfm_viewer_windows[0]
        self.assertIsNotNone(welcome._startup_chooser_frame)
        self.assertTrue(utility.winfo_exists())

        welcome._close_window()
        # Root-owned keyboard callbacks must survive the window that created them.
        with mock.patch.object(gui.filedialog, "askopenfilename", return_value="") as dialog:
            utility.session_entry.focus_force()
            root.update()
            utility.session_entry.event_generate("<Control-o>")
            root.update()
            dialog.assert_called_once()
        self.assertEqual(len(root._rfm_viewer_windows), 1)

    def test_closing_welcome_keeps_ccg_alive_until_its_own_close(self) -> None:
        with mock.patch.object(gui, "viewer_settings_path", return_value=Path(self.directory.name) / "settings.json"):
            welcome = gui.RFMViewer()
        root = welcome._app_root
        welcome._open_crosscorrelogram()
        utility = root._rfm_crosscorrelogram_window
        welcome.tk.call(welcome.protocol("WM_DELETE_WINDOW"))
        root.update()
        self.assertTrue(utility.winfo_exists())
        self.assertFalse(root._rfm_quitting)
        utility.destroy()
        root.update()
        self.assertEqual(root._rfm_quitting, sys.platform != "darwin")
        if not root._rfm_quitting:
            root._rfm_application.quit()

    def test_macos_close_all_keeps_root_and_reopen_creates_welcome(self) -> None:
        root = self.app._app_root
        application = root._rfm_application
        self.addCleanup(application.quit)
        self.app._open_crosscorrelogram()
        utility = root._rfm_crosscorrelogram_window
        root.tk.createcommand("::rfmap_test_reopen", application.reopen)
        with (
            mock.patch.object(gui.sys, "platform", "darwin"),
            mock.patch.object(gui, "set_macos_welcome_chrome", return_value=False),
        ):
            application.close_all_windows()
            self.app = None
            root.update()
            self.assertFalse(root._rfm_quitting)
            self.assertEqual(root._rfm_viewer_windows, [])
            self.assertIsNone(root._rfm_active_viewer)
            self.assertFalse(utility.winfo_exists())
            root.tk.call("::rfmap_test_reopen")
            root.update()
            self.assertEqual(len(root._rfm_viewer_windows), 1)
            welcome = root._rfm_viewer_windows[0]
            self.assertIsNotNone(welcome._startup_chooser_frame)
            root.tk.call("::rfmap_test_reopen")
            self.assertEqual(root._rfm_viewer_windows, [welcome])

    def test_close_all_leaves_every_window_open_while_exporting(self) -> None:
        application = self.app._app_root._rfm_application
        with (
            mock.patch.object(gui, "_active_export_jobs", return_value=[object()]),
            mock.patch.object(gui.messagebox, "showinfo") as notice,
        ):
            application.close_all_windows()
        notice.assert_called_once()
        self.assertTrue(self.app.winfo_exists())
        self.assertFalse(self.app._app_root._rfm_quitting)

    def test_macos_close_all_shortcut_checks_every_export_before_closing(self) -> None:
        root = self.app._app_root
        application = root._rfm_application
        self.addCleanup(application.quit)
        with mock.patch.object(gui.sys, "platform", "darwin"):
            other = gui.RFMViewer(
                rf_model_module.RFMappingData(self.app.data.path), master=root,
            )
            self.app._open_crosscorrelogram()
            utility = root._rfm_crosscorrelogram_window
            option_event = SimpleNamespace(
                keysym="??", char="∑", state=24, keycode=226501137,
            )
            with (
                mock.patch.object(
                    gui, "_active_export_jobs",
                    side_effect=lambda _root, owner=None: [object()] if owner in (None, other) else [],
                ),
                mock.patch.object(gui.messagebox, "showinfo") as notice,
            ):
                for window in (self.app, utility):
                    self.assertTrue(window.bind("<Command-Option-KeyPress>"))
                    window.focus_force()
                    root.update()
                    window.event_generate("<Command-Option-w>")
                    root.update()
                    self.assertEqual(application.close_all_option_key(option_event), "break")
                    self.assertTrue(self.app.winfo_exists())
                    self.assertTrue(other.winfo_exists())
                    self.assertTrue(utility.winfo_exists())
                self.assertEqual(notice.call_count, 4)
            self.app.focus_force()
            root.update()
            with mock.patch.object(gui, "_active_export_jobs", return_value=[]) as exports:
                self.assertEqual(application.close_all_option_key(option_event), "break")
                root.update()
            self.app = None
            self.assertEqual(root._rfm_viewer_windows, [])
            self.assertFalse(utility.winfo_exists())
            self.assertFalse(root._rfm_quitting)
            self.assertEqual(sum(len(call.args) == 1 for call in exports.call_args_list), 1)

    def test_macos_reopen_raises_utility_without_extra_welcome(self) -> None:
        root = self.app._app_root
        application = root._rfm_application
        self.addCleanup(application.quit)
        self.app._open_crosscorrelogram()
        utility = root._rfm_crosscorrelogram_window
        with mock.patch.object(gui.sys, "platform", "darwin"):
            self.app._close_window()
            self.app = None
            application.reopen()
            root.update()
        self.assertEqual(root._rfm_viewer_windows, [])
        self.assertTrue(utility.winfo_exists())

    def test_menus_offer_close_all_without_welcome_command(self) -> None:
        windows = [self.app, gui.RFMViewer(master=self.app._app_root)]
        self.addCleanup(windows[-1].destroy)
        for window in windows:
            menu = window._menu
            file_menu = menu.nametowidget(menu.entrycget("File", "menu"))
            labels = [
                file_menu.entrycget(index, "label")
                for index in range(file_menu.index("end") + 1)
                if file_menu.type(index) != "separator"
            ]
            self.assertNotIn("Welcome to RF Map Viewer", labels)
            self.assertIn("Close All Windows", labels)

    def test_about_is_available_from_welcome_and_open_documents(self) -> None:
        welcome = gui.RFMViewer(master=self.app._app_root)
        self.addCleanup(welcome.destroy)
        for window in (welcome, self.app):
            help_menu = window._menu.nametowidget(window._menu.entrycget("Help", "menu"))
            with (self.subTest(window=window.document_title), mock.patch.object(window, "tk") as tk_api,
                  mock.patch.object(gui.messagebox, "showinfo") as about):
                tk_api.call.return_value = "win32"
                help_menu.invoke("About RF Map Viewer")
                self.assertIn(constants_module.APP_DISPLAY_VERSION, about.call_args.kwargs["detail"])
                self.assertIs(about.call_args.kwargs["parent"], window.workspace)
                tk_api.call.return_value = "aqua"
                help_menu.invoke("About RF Map Viewer")
                tk_api.call.assert_called_with("::tk::mac::standardAboutPanel")

    def test_settings_closed_by_application_does_not_leave_stale_owner(self) -> None:
        root = self.app._app_root
        first = self.app
        second = gui.RFMViewer(rf_model_module.RFMappingData(first.data.path), master=root)
        self.app = second
        root._rfm_active_viewer = first
        first._show_settings()
        settings = root._rfm_settings_window
        with mock.patch.object(root, "focus_get", return_value=settings):
            root._rfm_application.close_active_window()
        self.assertIsNone(root._rfm_settings_window)
        first._close_window()
        root.update()
        self.assertEqual(root._rfm_viewer_windows, [second])
        second._step_unit(1)
        self.assertEqual(second._selected_unit_id_value(), 8)

    def test_welcome_settings_save_defaults_before_opening_a_document(self) -> None:
        first = self.app
        root = first._app_root
        path = first.data.path
        welcome = self.app = gui.RFMViewer(master=root)
        first._close_window()
        welcome.update()
        if sys.platform == "darwin":
            root.tk.call("::tk::mac::ShowPreferences")
        else:
            menu = welcome._menu
            view = menu.nametowidget(menu.entrycget("View", "menu"))
            self.assertEqual(view.entrycget("Settings…", "accelerator"), "Ctrl+,")
            view.invoke("Settings…")
        dialog = root._rfm_settings_window
        self.assertIsInstance(dialog, settings_window_module.SettingsWindow)
        self.assertIs(dialog.owner, welcome)
        self.assertIn("Example", dialog.rf_result_path_preview_var.get())
        dialog.rf_flip_y_var.set(True)
        dialog._save()
        self.assertIsNone(root._rfm_settings_window)
        self.assertFalse(welcome._viewer_ready)
        self.assertTrue(settings_module.load_viewer_settings(root._rfm_settings_path).rf_flip_y)

        welcome._open_document_path(path)
        deadline = time.monotonic() + 10
        while not welcome._viewer_ready and time.monotonic() < deadline:
            welcome.update()
            time.sleep(0.005)
        self.assertTrue(welcome._viewer_ready)
        self.assertTrue(welcome.flip_y_var.get())

    def test_settings_long_form_scrolls_at_minimum_height(self) -> None:
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        settings.geometry("720x640")
        tab_id = settings._tab_widget_by_name["RF Map"]
        settings.notebook.select(tab_id)
        settings.update()
        canvas = settings._tab_canvases[tab_id]
        self.assertLess(canvas.yview()[1], 1.0)
        canvas.event_generate("<MouseWheel>", delta=-120)
        settings.update()
        self.assertGreater(canvas.yview()[0], 0.0)
        form = settings.rf_zero_bin_threshold_entry.master
        last_control = next(
            child for child in form.winfo_children()
            if isinstance(child, tk_support_module.ttk.Spinbox)
            and str(child.cget("textvariable")) == str(settings.rf_smooth_radius_var)
        )
        last_control.focus_force()
        settings.update()
        self.assertGreaterEqual(last_control.winfo_rooty(), canvas.winfo_rooty())
        self.assertLessEqual(
            last_control.winfo_rooty() + last_control.winfo_height(),
            canvas.winfo_rooty() + canvas.winfo_height(),
        )

    def test_welcome_opens_selected_recent_and_records_success(self) -> None:
        self.recent_paths.extend([self.app.data.path, Path(self.directory.name) / "missing.rfmap"])
        welcome = gui.RFMViewer(master=self.app._app_root)
        self.addCleanup(welcome.destroy)
        frame = welcome._startup_chooser_frame
        self.assertEqual(len(frame.recent_list.paths), 2)
        with mock.patch.object(gui.filedialog, "askopenfilename") as dialog:
            frame.recent_list.open_selected()
            deadline = time.monotonic() + 5
            while not welcome._viewer_ready and time.monotonic() < deadline:
                welcome.update()
                time.sleep(0.01)
            self.assertTrue(welcome._viewer_ready)
            self.assertEqual(tuple(map(bool, welcome.resizable())), (True, True))
            self.assertEqual(welcome.data.path, self.app.data.path)
            self.record_recent.assert_called_with(self.app.data.path)
            dialog.assert_not_called()

    def test_unavailable_recent_returns_to_welcome_and_keeps_ccg(self) -> None:
        self.recent_paths.append(Path(self.directory.name) / "missing.rfmap")
        welcome = gui.RFMViewer(master=self.app._app_root)
        self.addCleanup(welcome.destroy)
        welcome._open_crosscorrelogram()
        utility = self.app._app_root._rfm_crosscorrelogram_window
        self.addCleanup(utility.destroy)
        self.record_recent.reset_mock()
        with mock.patch.object(gui.messagebox, "showerror") as error:
            welcome._startup_chooser_frame.recent_list.open_selected()
            deadline = time.monotonic() + 5
            while not error.called and time.monotonic() < deadline:
                welcome.update()
                time.sleep(0.01)
            error.assert_called_once()
        self.assertIsNotNone(welcome._startup_chooser_frame)
        self.assertIsNone(welcome._startup_loading_frame)
        self.assertTrue(utility.winfo_exists())
        self.record_recent.assert_not_called()

    def test_recent_menus_and_welcome_windows_refresh_on_open_and_clear(self) -> None:
        self.recent_paths.append(self.app.data.path)
        welcomes = [gui.RFMViewer(master=self.app._app_root) for _ in range(2)]
        menus = []
        for welcome in welcomes:
            self.addCleanup(welcome.destroy)
            file_menu = welcome.nametowidget(welcome._menu.entrycget("File", "menu"))
            menus.append(welcome.nametowidget(file_menu.entrycget("Open Recent", "menu")))
        for menu in menus:
            self.assertIn(self.app.data.path.name, menu.entrycget(0, "label"))
        new_path = Path(self.directory.name) / "second.rfmap"
        new_path.write_bytes(self.app.data.path.read_bytes())
        self.record_recent.side_effect = lambda path: self.recent_paths.insert(0, path)
        opened = self.app._open_json_window(new_path)
        self.addCleanup(opened.destroy)
        for menu, welcome in zip(menus, welcomes):
            self.assertIn(new_path.name, menu.entrycget(0, "label"))
            self.assertEqual(welcome._startup_chooser_frame.recent_list.paths[0], opened.data.path)
        menus[0].invoke("Clear Recent")
        self.assertTrue(self.app.data.path.exists())
        for menu, welcome in zip(menus, welcomes):
            self.assertEqual(menu.entrycget("Clear Recent", "state"), "disabled")
            frame = welcome._startup_chooser_frame
            self.assertEqual(frame.recent_list.paths, ())
            self.assertIsNone(frame.recent_list.selected_path)

    def test_recent_keyboard_selection_stays_visible_and_survives_refresh(self) -> None:
        self.recent_paths.extend(Path(f"/example/Probe{index}.rfmap") for index in range(12))
        welcome = gui.RFMViewer(master=self.app._app_root)
        self.addCleanup(welcome.destroy)
        welcome.update()
        listing = welcome._startup_chooser_frame.recent_list
        self.assertEqual(listing.selected_path, self.recent_paths[0])
        self.assertEqual(listing.canvasy(0), 0)
        listing.focus_force()
        listing.event_generate("<End>")
        welcome.update()
        self.assertEqual(listing.selected_path, self.recent_paths[-1])
        self.assertGreater(listing.canvasy(listing.winfo_height()), 11 * listing._row_height)
        listing.refresh(list(reversed(self.recent_paths)))
        self.assertEqual(listing.selected_path, self.recent_paths[-1])
        self.assertEqual(listing.canvasy(0), 0)
        with mock.patch.object(listing, "_open_recent") as open_recent:
            listing.event_generate("<Return>")
            open_recent.assert_called_once_with(self.recent_paths[-1])

    def test_delayed_macos_document_open_never_opens_file_chooser(self) -> None:
        with (
            mock.patch.object(gui.sys, "platform", "darwin"),
            mock.patch.object(gui.filedialog, "askopenfilename", return_value="") as dialog,
        ):
            viewer = gui.RFMViewer(master=self.app._app_root)
            self.addCleanup(viewer.destroy)
            # Finder may deliver the file after the former 200 ms picker timer.
            viewer.after(
                350,
                lambda: viewer.tk.call("::tk::mac::OpenDocument", str(self.app.data.path)),
            )
            deadline = time.monotonic() + 5
            while not viewer._viewer_ready and time.monotonic() < deadline:
                viewer.update()
                time.sleep(0.01)

            self.assertTrue(viewer._viewer_ready)
            self.assertEqual(viewer.data.path, self.app.data.path)
            dialog.assert_not_called()

    def test_macos_application_open_shows_nonmodal_welcome(self) -> None:
        with (
            mock.patch.object(gui.sys, "platform", "darwin"),
            mock.patch.object(gui.filedialog, "askopenfilename", return_value="") as dialog,
        ):
            viewer = gui.RFMViewer(master=self.app._app_root)
            self.addCleanup(viewer.destroy)
            viewer.tk.call("::tk::mac::OpenApplication")
            viewer.update()

            dialog.assert_not_called()
            self.assertFalse(viewer._viewer_ready)
            self.assertIsNotNone(viewer._startup_chooser_frame)
            self.assertIsNone(viewer.grab_current())

    def test_macos_application_open_during_tk_initialization_is_preserved(self) -> None:
        loadtk = gui.tk.Tk.loadtk

        def loadtk_with_application_event(root) -> None:
            # A Python createcommand callback here aborts inside macOS Tk_Init.
            self.assertEqual(
                root.tk.call("info", "procs", "::tk::mac::OpenApplication"),
                ("::tk::mac::OpenApplication",),
            )
            root.tk.call("::tk::mac::OpenApplication")
            loadtk(root)

        with (
            mock.patch.object(gui.sys, "platform", "darwin"),
            mock.patch.object(gui.tk.Tk, "loadtk", loadtk_with_application_event),
            mock.patch.object(gui.filedialog, "askopenfilename", return_value="") as dialog,
        ):
            viewer = gui.RFMViewer()
            self.addCleanup(viewer.destroy)
            viewer.update()

            dialog.assert_not_called()
            self.assertFalse(viewer._viewer_ready)

    def test_macos_application_open_does_not_interrupt_pending_document(self) -> None:
        with (
            mock.patch.object(gui.sys, "platform", "darwin"),
            mock.patch.object(gui.filedialog, "askopenfilename", return_value="") as dialog,
        ):
            viewer = gui.RFMViewer(master=self.app._app_root)
            self.addCleanup(viewer.destroy)
            viewer.tk.call("::tk::mac::OpenDocument", str(self.app.data.path))
            viewer.tk.call("::tk::mac::OpenApplication")
            deadline = time.monotonic() + 5
            while not viewer._viewer_ready and time.monotonic() < deadline:
                viewer.update()
                time.sleep(0.01)

            self.assertTrue(viewer._viewer_ready)
            dialog.assert_not_called()

    def test_rf_subtraction_shortcut_controls_and_display_toggle(self) -> None:
        self.app.settings = replace(self.app.settings, rf_difference_start_ms=8, rf_difference_end_ms=16)
        self.app._reset_rf_window_defaults()
        self.app._select_tab(0)
        self.app.update()
        self.app.range_start_ms_var.set("8")
        self.app.range_end_ms_var.set("16")
        self.app.subtract_start_ms_var.set("0")
        self.app.subtract_end_ms_var.set("8")
        self.app._on_range_changed()
        original = self.app._current_matrix()
        for widget in (self.app.canvases["rf"], self.app.notebook):
            widget.focus_force()
            self.app.update()
            widget.event_generate("<KeyPress-minus>")
            self.app.update()
            self.assertTrue(self.app.rf_subtract_var.get())
            self.assertTrue(self.app.subtract_controls_frame.winfo_ismapped())
            self.assertEqual(self.app._rf_window_expression(), "(8 ms – 16 ms) − (0 ms – 8 ms)")
            # Each cell has the same counts in these two complete periods.
            self.assertEqual(self.app._current_matrix(), [[0.0] * 3, [0.0] * 3])
            self.assertEqual(len(self.app._visible_timeline_bins(self.app._time_group_count())), self.app._time_group_count())
            self.app._toggle_rf_subtraction()
            self.assertEqual(self.app._current_matrix(), original)
        self.app.notebook.focus_force()
        self.app.update()
        self.app.notebook.event_generate("<KeyPress-d>")
        self.app.update()
        self.assertTrue(self.app.display_expanded_var.get())
        self.assertEqual(self.app.display_toggle_button.cget("text"), "Hide")
        self.assertEqual(self.app._view_menu.entrycget(self.app._display_options_menu_index, "accelerator"), "D")
        self.app.notebook.event_generate("<KeyPress-d>")
        self.app.update()
        self.assertFalse(self.app.display_expanded_var.get())
        self.assertEqual(self.app.display_toggle_button.cget("text"), "Display")
        self.app.range_start_spin.focus_force()
        self.app.update()
        self.assertIs(self.app.focus_get(), self.app.range_start_spin)
        self.app.range_start_spin.delete(0, "end")
        # An incomplete "-" can normalize during control refresh; test shortcut routing.
        with mock.patch.object(
            self.app, "_run_navigation_shortcut", wraps=self.app._run_navigation_shortcut,
        ) as shortcut:
            self.app.range_start_spin.event_generate("<KeyPress-minus>")
            self.app.update()
        shortcut.assert_called_once()
        event = shortcut.call_args.args[0]
        self.assertIs(event.widget, self.app.range_start_spin)
        self.assertIn(event.keysym, {"minus", "-"})
        self.assertFalse(self.app.rf_subtract_var.get())

    def test_rf_subtraction_plot_csv_snapshot_and_cell_readouts_agree(self) -> None:
        payload = current_rf_payload({
            "unitsSpikeCounts": [[[[1, 4], [2, 4], [0, 0]], [[3, 0], [2, 3], [2, 2]]]],
            "unitsSpikeCountsSize": [1, 2, 3, 2],
            "unitPool": [7], "xPositions": [-1, 0, 1], "yPositions": [-1, 1],
            "timeBinEdges": [0, 0.001, 0.003],
        }, [[1, 1, 0], [1, 1, 1]], [[10, 10, 0], [10, 10, 20]])
        path = self.app.data.path.with_name("unequal-windows.json")
        path.write_text(json.dumps(payload))
        self.app._load_json_path(path)
        self.app.settings = replace(self.app.settings, rf_filter_units_with_zero_bins=False)
        self.app._select_tab(0)
        self.app.palette_var.set("Inferno")
        self.app._toggle_rf_subtraction()
        self.app.range_start_ms_var.set("0")
        self.app.range_end_ms_var.set("1")
        self.app.subtract_start_ms_var.set("1")
        self.app.subtract_end_ms_var.set("3")
        self.app._on_range_changed()
        expected = [[-100.0, 0.0, None], [300.0, 50.0, 50.0]]
        displayed = self.app.workspace_document.displayed_rf_map()
        self.assertEqual((displayed.unit_id, displayed.unit_index, displayed.unit), (7, 0, "Hz"))
        self.assertEqual(displayed.window.bounds_ms, (0, 1))
        self.assertEqual(displayed.subtract_window.bounds_ms, (1, 3))
        self.assertEqual(displayed.x_groups, ((0, 0), (1, 1), (2, 2)))
        self.assertEqual(displayed.value_bounds, (-100, 300))
        self.assertEqual(displayed.bounds, (-300, 300))
        self.assertEqual(displayed.values, expected)
        self.assertEqual(self.app._current_matrix(), expected)
        self.assertEqual(self.app._prepare_rf_plot_matrix()[0], expected)
        self.assertIn("-100 Hz", self.app._cell_tooltip_text((0, 0, 0, 0)))
        self.assertIn("-100 Hz", self.app._cell_inspector_texts(0, 0, 0, 0)[1])
        self.assertIn("n/a Hz", self.app._cell_tooltip_text((0, 0, 2, 2)))
        palette = constants_module.RF_DIFFERENCE_PALETTE
        self.assertEqual(self.app.palette_combo.get(), palette)
        self.app._cycle_palette()
        self.assertEqual(self.app.palette_var.get(), "Inferno")
        snapshot = figure_composer_module.FigureViewerSnapshot.capture(self.app)
        self.assertEqual(snapshot.rf_subtract_source_range, (1, 1))
        self.assertEqual(figure_composer_module.GUIFigureDataProvider(self.app.data, snapshot)._rf_matrix(0, polar=False), expected)
        for polar in (False, True):
            self.app.polar_layout_var.set(polar)
            self.app._draw_rf()
            canvas = self.app.canvases["rf"]
            items = canvas.find_all()
            cell_type = "polygon" if polar else "rectangle"
            cells = [item for item in items if canvas.type(item) == cell_type][:6]
            self.assertCountEqual(
                [canvas.itemcget(item, "fill") for item in cells],
                [palette_color(v, -300, 300, palette) for row in expected for v in row],
            )
            labels = {canvas.itemcget(i, "text") for i in items if canvas.type(i) == "text"}
            self.assertTrue({"-300", "0", "300", "Δ Hz", "No data"} <= labels)
        destination = Path(self.directory.name) / "difference.csv"
        with mock.patch.object(tk_support_module.filedialog, "asksaveasfilename", return_value=str(destination)), mock.patch.object(tk_support_module.messagebox, "showinfo"):
            self.app._export_current_matrix()
        with destination.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([row["value"] for row in rows], ["-100.0", "0.0", "", "300.0", "50.0", "50.0"])
        self.assertTrue(all(row["rf_window_operation"] == "A - B" for row in rows))
        self.assertTrue(all(row["palette"] == palette for row in rows))
        self.assertEqual((rows[0]["rf_subtract_start_ms"], rows[0]["rf_subtract_end_ms"]), ("1.0", "3.0"))
        self.app.value_mode_var.set(constants_module.VALUE_MODE_COUNT)
        self.assertEqual(self.app._prepare_rf_plot_matrix()[0], [[-3.0, -2.0, None], [3.0, -1.0, 0.0]])
        self.assertIn("-3 spikes", self.app._cell_tooltip_text((0, 0, 0, 0)))
        self.app._toggle_rf_subtraction()
        self.assertEqual(self.app.palette_combo.get(), "Inferno")

    def test_rf_subtraction_normalizes_both_ranges_and_fits_minimum_window(self) -> None:
        self.app._select_tab(0)
        # Aqua limits windows to the screen unless an explicit maximum is set;
        # the CI desktop can be narrower than the viewer's minimum window.
        self.app.maxsize(1120, 720)
        self.app.geometry("1120x720")
        self.app._toggle_rf_subtraction()
        self.app.range_start_ms_var.set("999")
        self.app.range_end_ms_var.set("-999")
        self.app.subtract_start_ms_var.set("17.8")
        self.app.subtract_end_ms_var.set("8.2")
        self.app._on_range_changed()
        self.app._toggle_display_controls()
        self.app.update()
        self.assertEqual(
            (self.app.winfo_width(), self.app.winfo_height()), (1120, 720),
            f"screen={self.app.winfo_screenwidth()}x{self.app.winfo_screenheight()}, "
            f"maximum={self.app.maxsize()}",
        )
        self.assertEqual(self.app._selected_time_bounds_ms(), (0.0, 30.0))
        self.assertEqual(self.app._source_bins_for_subtract_controls(), (8, 17))
        self.assertEqual(self.app.subtract_start_ms_var.get(), "8")
        self.assertEqual(self.app.subtract_end_ms_var.get(), "18")
        for widget in (self.app.reset_plot_range_button, self.app.display_toggle_button):
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(), self.app.winfo_rootx() + self.app.winfo_width())
        self.assertGreaterEqual(self.app.display_controls_frame.winfo_rooty(), self.app.range_controls_frame.winfo_rooty() + self.app.range_controls_frame.winfo_height())
        self.app._toggle_rf_subtraction()
        self.app.update()
        for widget in (self.app.reset_plot_range_button, self.app.display_toggle_button):
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(), self.app.winfo_rootx() + self.app.winfo_width())

    def test_rf_subtraction_pairs_both_windows_and_mode(self) -> None:
        second = self.app._open_json_window(self.app.data.path)
        self.assertIsNotNone(second)
        self.addCleanup(second.destroy)
        select_sync_partners(self.app, [second])
        self.app._toggle_rf_subtraction()
        self.app.range_start_ms_var.set("8")
        self.app.range_end_ms_var.set("16")
        self.app.subtract_start_ms_var.set("0")
        self.app.subtract_end_ms_var.set("8")
        self.app._on_range_changed()
        self.assertTrue(second.rf_subtract_var.get())
        self.assertEqual(second._rf_window_expression(), "(8 ms – 16 ms) − (0 ms – 8 ms)")
        self.assertEqual(second._current_matrix(), self.app._current_matrix())
        second.subtract_end_ms_var.set("4")
        second._on_range_changed()
        self.assertEqual(self.app.subtract_end_ms_var.get(), "4")
        second._toggle_rf_subtraction()
        self.assertFalse(self.app.rf_subtract_var.get())
        first_range = self.app._selected_time_bounds_ms()
        self.app._toggle_zero_bin_filter()
        self.assertFalse(second.settings.rf_filter_units_with_zero_bins)
        self.assertFalse(self.app.settings.rf_filter_units_with_zero_bins)
        self.assertEqual(self.app._selected_time_bounds_ms(), first_range)

    def test_settings_save_default_mode_and_independent_rf_windows(self) -> None:
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        settings.rf_window_mode_var.set("A − B")
        settings.rf_sum_start_var.set("0")
        settings.rf_sum_end_var.set("20")
        settings.rf_difference_start_var.set("8")
        settings.rf_difference_end_var.set("16")
        settings.rf_subtract_start_var.set("0")
        settings.rf_subtract_end_var.set("8")
        settings._save()
        stored = settings_module.load_viewer_settings(self.app._app_root._rfm_settings_path)
        self.assertTrue(stored.rf_subtract)
        self.assertEqual((stored.rf_difference_start_ms, stored.rf_difference_end_ms), (8, 16))
        self.assertEqual((stored.rf_subtract_start_ms, stored.rf_subtract_end_ms), (0, 8))
        self.assertEqual(self.app._rf_window_expression(), "(8 ms – 16 ms) − (0 ms – 8 ms)")
        self.app.range_end_ms_var.set("18")
        self.app._on_range_changed()
        self.app._toggle_rf_subtraction()
        self.assertEqual(self.app._selected_time_bounds_ms(), (0.0, 20.0))
        self.app._toggle_rf_subtraction()
        self.assertEqual(self.app._selected_time_bounds_ms()[0], 8.0)
        self.assertAlmostEqual(self.app._selected_time_bounds_ms()[1], 18.0)
        second = self.app._open_json_window(self.app.data.path)
        self.addCleanup(second.destroy)
        self.assertTrue(second.rf_subtract_var.get())
        self.assertEqual(second._rf_window_expression(), "(8 ms – 16 ms) − (0 ms – 8 ms)")

    def test_settings_reject_invalid_subtraction_windows(self) -> None:
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        for start_var, end_var in (
            (settings.rf_difference_start_var, settings.rf_difference_end_var),
            (settings.rf_subtract_start_var, settings.rf_subtract_end_var),
        ):
            original = (start_var.get(), end_var.get())
            for first, last in (("20", "10"), ("10", "10"), ("nan", "20"), ("0", "inf"), ("bad", "20")):
                start_var.set(first)
                end_var.set(last)
                with self.assertRaises(settings_window_module.SettingsValidationError):
                    settings._validated_settings()
            start_var.set(original[0])
            end_var.set(original[1])

    def test_unit_filter_shortcut_restores_units_without_changing_live_controls(self) -> None:
        self.app._select_tab(0)
        self.app.range_start_ms_var.set("0")
        self.app.range_end_ms_var.set("1")
        self.app.time_res_ms_var.set("3")
        self.app.palette_var.set("Viridis")
        self.app._on_range_changed()
        self.assertEqual(self.app._local_quality_visible_unit_ids(), [])
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        settings.rf_subtract_end_var.set("50")  # An unrelated, unsaved edit.
        self.app._bind_unit_filter_shortcut()
        canvas = self.app.canvases["rf"]
        primary = "Command" if sys.platform == "darwin" else "Control"
        sequences = [f"<{primary}-Shift-period>", f"<{primary}-Shift-greater>"]
        # Xvfb cannot map kana_fullstop to a keycode and generates "??".
        # Exercise the IME keysym on Aqua, where the physical key reports it.
        if self.app.tk.call("tk", "windowingsystem") == "aqua":
            sequences.append("<Command-Shift-kana_fullstop>")
        for sequence in sequences:
            canvas.focus_force()
            self.app.update()
            canvas.event_generate(sequence)
            self.app.update()
            self.assertFalse(self.app.settings.rf_filter_units_with_zero_bins)
            self.assertEqual(self.app._local_quality_visible_unit_ids(), [7, 8])
            self.assertFalse(settings.rf_filter_units_with_zero_bins_var.get())
            self.assertEqual(settings.rf_subtract_end_var.get(), "50")
            self.assertEqual(self.app._selected_time_bounds_ms(), (0.0, 1.0))
            self.assertEqual(self.app.time_res_ms_var.get(), "3")
            self.assertEqual(self.app.palette_var.get(), "Viridis")
            self.assertFalse(settings_module.load_viewer_settings(self.app._app_root._rfm_settings_path).rf_filter_units_with_zero_bins)
            canvas.event_generate(sequence)
            self.app.update()
            self.assertTrue(self.app.settings.rf_filter_units_with_zero_bins)
            self.assertEqual(self.app._local_quality_visible_unit_ids(), [])
        canvas.event_generate("<KeyPress-greater>")
        self.app.update()
        self.assertNotEqual(self.app.time_res_ms_var.get(), "3")
        self.assertTrue(self.app.settings.rf_filter_units_with_zero_bins)
        self.app._bind_unit_filter_shortcut(settings)
        settings.notebook.focus_force()
        self.app.update()
        settings.notebook.event_generate(sequences[-1])
        self.app.update()
        self.assertFalse(self.app.settings.rf_filter_units_with_zero_bins)
        self.assertFalse(settings.rf_filter_units_with_zero_bins_var.get())

    def test_zero_spike_unit_filter_settings_validate_current_spatial_max(self) -> None:
        settings_value = replace(
            settings_module.ViewerSettings(),
            rf_filter_units_with_zero_bins=True,
            rf_zero_bin_threshold=1,
        )
        self.app.settings = settings_value
        self.app._app_root._rfm_settings = settings_value
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        assert isinstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings._close)

        self.assertTrue(settings.rf_filter_units_with_zero_bins_var.get())
        self.assertEqual(settings.rf_zero_bin_threshold_var.get(), "1")
        self.assertTrue(settings.rf_zero_bin_threshold_entry.instate(["!disabled"]))

        settings.rf_filter_units_with_zero_bins_var.set(False)
        settings._sync_dependent_controls()
        self.assertTrue(settings.rf_zero_bin_threshold_entry.instate(["disabled"]))

        settings.rf_filter_units_with_zero_bins_var.set(True)
        settings.rf_zero_bin_threshold_var.set("+2")
        self.assertEqual(settings._validated_settings().rf_zero_bin_threshold, 2)

        settings.rf_zero_bin_threshold_var.set("7")
        with self.assertRaisesRegex(settings_window_module.SettingsValidationError, r"max is 6"):
            settings._validated_settings()
        settings.rf_zero_bin_threshold_var.set("0")
        with self.assertRaisesRegex(settings_window_module.SettingsValidationError, "positive integer"):
            settings._validated_settings()

    def test_tuning_curve_session_requires_positive_int_and_reloads(self) -> None:
        settings_value = replace(
            self.app.settings,
            show_tuning_curve=True,
            auto_load_tuning_curve=True,
            tuning_curve_session=1,
        )
        self.app.settings = settings_value
        self.app._app_root._rfm_settings = settings_value
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        assert isinstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings._close)

        self.assertEqual(settings.tuning_curve_session_var.get(), "1")
        self.assertTrue(settings.tuning_curve_session_entry.instate(["!disabled"]))
        settings.auto_load_tuning_curve_var.set(False)
        settings._sync_dependent_controls()
        self.assertTrue(settings.tuning_curve_session_entry.instate(["disabled"]))
        settings.auto_load_tuning_curve_var.set(True)

        for invalid in ("", "0", "-2", "1.5"):
            with self.subTest(session=invalid):
                settings.tuning_curve_session_var.set(invalid)
                with self.assertRaisesRegex(
                    settings_window_module.SettingsValidationError,
                    "Tuning Curve Session must be a positive integer",
                ):
                    settings._validated_settings()
        settings.tuning_curve_session_var.set("3")
        self.assertEqual(settings._validated_settings().tuning_curve_session, 3)
        settings._close()

        self.app.tuning_curve_data = mock.MagicMock()
        self.app._tuning_curve_candidate = Path("old-session.tc")
        self.app.data._hd_tuning = mock.MagicMock()
        self.app.data._hd_tuning_checked = True
        with mock.patch.object(self.app, "_schedule_optional_autoload") as schedule:
            self.assertTrue(
                self.app._apply_viewer_settings(
                    replace(settings_value, tuning_curve_session=3),
                    persist=False,
                    broadcast=False,
                )
            )
        schedule.assert_called_once_with()
        self.assertEqual(self.app.settings.tuning_curve_session, 3)
        self.assertIsNone(self.app.tuning_curve_data)
        self.assertIsNone(self.app._tuning_curve_candidate)
        self.assertIsNone(self.app.data._hd_tuning)

    def test_zero_spike_filter_tracks_rf_window_and_can_restore_all_units(self) -> None:
        payload = current_rf_payload({
            "unitsSpikeCounts": [
                [[[1, 0], [1, 0], [1, 0]]],
                [[[0, 1], [0, 1], [0, 1]]],
            ],
            "unitsSpikeCountsSize": [2, 1, 3, 2],
            "unitPool": [10, 20],
            "xPositions": [-1, 0, 1],
            "yPositions": [0],
            "timeBinEdges": [0.0, 0.1, 0.2],
        })
        path = Path(self.directory.name) / "unit-filter.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        settings_value = replace(
            settings_module.ViewerSettings(),
            rf_sum_start_ms=0.0,
            rf_sum_end_ms=200.0,
            rf_filter_units_with_zero_bins=True,
            rf_zero_bin_threshold=1,
        )
        self.app._app_root._rfm_settings = settings_value
        self.app._load_json_path(path)

        self.assertEqual(self.app._unit_navigation_ids(), [10, 20])
        self.app._set_selected_unit_id(10)
        self.app.range_start_ms_var.set("100")
        self.app.range_end_ms_var.set("200")
        self.app._on_range_changed()
        self.assertEqual(self.app._unit_navigation_ids(), [20])
        self.assertEqual(self.app._selected_unit_id_value(), 20)

        composer = studio_module.FigureExportWindow(figure_composer_module.FigureOutputRequest.capture(self.app))
        self.addCleanup(composer._close)
        self.assertEqual(composer.unit_ids, (20,))
        self.assertEqual(composer.unit_list.size(), 1)
        self.assertIn("Unit 20", composer.unit_list.get(0))

        filter_off = replace(
            self.app.settings,
            rf_filter_units_with_zero_bins=False,
        )
        self.assertTrue(
            self.app._apply_viewer_settings(
                filter_off,
                persist=False,
                broadcast=False,
            )
        )
        self.assertEqual(self.app._unit_navigation_ids(), [10, 20])

    def test_unit_picker_snaps_filter_window_once_per_list_not_per_unit(self) -> None:
        with mock.patch.object(
            self.app, "_snap_time_range_to_bins", wraps=self.app._snap_time_range_to_bins,
        ) as snap:
            self.app._sync_unit_combo()
        self.assertEqual(self.app._unit_combo_unit_ids, [7, 8])
        # One local list and one navigation list may each resolve the range.
        self.assertLessEqual(snap.call_count, 2)

    def test_cached_unit_filter_updates_the_paired_selection_and_picker(self) -> None:
        other = gui.RFMViewer(
            rf_model_module.RFMappingData(self.app.data.path), master=self.app._app_root,
        )
        self.addCleanup(other.destroy)
        self.app.update()
        cached = {0}
        archive = SimpleNamespace(
            cache_count=1, error=None, is_cached=lambda index: index in cached,
            request=lambda _index: None,
        )
        # Unit 8 is still provisionally visible in the first window, while the
        # other window already knows that it fails the zero-bin filter.
        with (
            mock.patch.object(self.app.data, "unit_archive", archive),
            mock.patch.object(self.app.data, "zero_spike_spatial_bin_count", side_effect=lambda index, *_: index),
            mock.patch.object(other.data, "zero_spike_spatial_bin_count", side_effect=lambda index, *_: index),
        ):
            self.app._set_selected_unit_id(8)
            select_sync_partners(self.app, [other])
            self.app._update_all()
            self.assertEqual(other._selected_unit_id_value(), 8)
            cached.add(1)
            archive.cache_count = 2
            self.app._poll_unit_cache()
            self.assertEqual(self.app._selected_unit_id_value(), 7)
            self.assertEqual(other._selected_unit_id_value(), 7)
            self.assertEqual(other._unit_combo_unit_ids, [7])

    def test_all_filtered_is_nonfatal_and_blocks_empty_figure_composer(self) -> None:
        payload = current_rf_payload({
            "unitsSpikeCounts": [[[[0], [0]]], [[[0], [0]]]],
            "unitsSpikeCountsSize": [2, 1, 2, 1],
            "unitPool": [10, 20],
            "xPositions": [-1, 1],
            "yPositions": [0],
            "timeBinEdges": [0.0, 0.1],
        })
        path = Path(self.directory.name) / "all-filtered.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        settings_value = replace(
            settings_module.ViewerSettings(),
            rf_sum_start_ms=0.0,
            rf_sum_end_ms=100.0,
            rf_filter_units_with_zero_bins=True,
            rf_zero_bin_threshold=1,
        )
        self.app._app_root._rfm_settings = settings_value
        self.app._load_json_path(path)

        self.assertEqual(self.app._unit_navigation_ids(), [])
        self.assertEqual(self.app.unit_idx.get(), -1)
        self.assertEqual(self.app._unit_combo_unit_ids, [])
        self.assertIn("No units pass", self.app.status_label.cget("text"))
        with mock.patch.object(tk_support_module.messagebox, "showinfo") as showinfo:
            self.app._open_figure_exporter()
        showinfo.assert_called_once()
        self.assertIsNone(self.app.__dict__.get("_figure_export_window"))

        self.assertTrue(
            self.app._apply_viewer_settings(
                replace(settings_value, rf_filter_units_with_zero_bins=False),
                persist=False,
                broadcast=False,
            )
        )
        self.assertEqual(self.app._unit_navigation_ids(), [10, 20])
        self.assertGreaterEqual(self.app.unit_idx.get(), 0)

    def test_global_polar_toggle_applies_to_spatial_tabs(self) -> None:
        self.app.polar_layout_var.set(True)
        self.app.notebook.select(0)
        self.app._draw_rf()
        self.assertEqual(self.app._canvas_layouts["rf"]["geometry"], "polar")

        self.app.notebook.select(1)
        self.app.rgb_mode_var.set(False)
        self.app._draw_delay()
        self.assertEqual(self.app._canvas_layouts["delay"]["geometry"], "polar")
        self.app.rgb_mode_var.set(True)
        self.app._draw_rgb()
        self.assertEqual(self.app._canvas_layouts["delay"]["geometry"], "polar")

    def test_polar_timeline_preview_cache_and_hit_testing(self) -> None:
        self.app.polar_layout_var.set(True)
        self.app.notebook.select(2)
        self.app.update()
        self.app._timeline_preview_cache_key = None
        self.app._draw_timeline()
        first_atlas = self.app._timeline_preview_images[-1]
        self.app._draw_timeline()
        self.assertIs(self.app._timeline_preview_images[-1], first_atlas)

        layout = self.app._timeline_cells[0]
        canvas = self.app.canvases["timeline"]
        event = SimpleNamespace(
            x=round(float(layout["cx"]) - canvas.canvasx(0)),
            y=round(
                float(layout["cy"])
                - (constants_module.INNER_BLANK_ROWS + 0.5) * float(layout["scale"])
                - canvas.canvasy(0)
            ),
        )
        hit = self.app._timeline_cell_at(event)
        self.assertIsNotNone(
            hit,
            f"event={(event.x, event.y)} content={(canvas.canvasx(event.x), canvas.canvasy(event.y))} "
            f"origin={(canvas.canvasx(0), canvas.canvasy(0))} layout={layout}",
        )
        self.assertEqual(hit[0], 0)

    def _destroy_app(self) -> None:
        if self.app is not None:
            self.app._quit_application()
            self.app = None
        gc.collect()

    def test_timeline_uses_and_reuses_one_raster_atlas(self) -> None:
        self.app.value_mode_var.set(constants_module.VALUE_MODE_COUNT)
        self.app._timeline_preview_cache_key = None
        self.app._draw_timeline()
        first_atlas = self.app._timeline_preview_images[-1]
        first_cache_key = self.app._timeline_preview_cache_key
        self.assertEqual(len(self.app._timeline_preview_images), 1)
        self.assertLess(len(self.app.canvases["timeline"].find_all()), 4 * self.app.data.n_bins)

        self.app._draw_timeline()
        self.assertIs(self.app._timeline_preview_images[-1], first_atlas)
        self.assertEqual(self.app._timeline_preview_cache_key, first_cache_key)

        # Keep the RF window inside this fixture's 0–30 ms axis so the
        # default zero-bin filter still leaves a unit available for drawing.
        self.app.range_start_ms_var.set("5")
        self.app.range_end_ms_var.set("15")
        self.app.selected_cell = (1, 1, 2, 2)
        self.app._draw_timeline()
        self.assertIs(self.app._timeline_preview_images[-1], first_atlas)
        self.assertEqual(self.app._timeline_preview_cache_key, first_cache_key)

        self.app.value_mode_var.set(constants_module.VALUE_MODE_RATE)
        self.app._draw_timeline()
        self.assertIsNot(self.app._timeline_preview_images[-1], first_atlas)
        self.assertNotEqual(self.app._timeline_preview_cache_key, first_cache_key)

    def test_inspector_smoothed_readout_matches_displayed_maps(self) -> None:
        self.app.smooth_radius_var.set(2)
        self.app.x_bins_var.set(2)
        self.app.flip_y_var.set(True)
        values, xs, ys = self.app._prepare_rf_plot_matrix()
        delay, entropy, _, _ = self.app._grouped_temporal_metric_matrices()
        for row, yg in enumerate(ys):
            for col, xg in enumerate(xs):
                _cell, _bins, response, _total, temporal = self.app._displayed_cell_readout((*yg, *xg))
                self.assertAlmostEqual(response, values[row][col])
                self.assertAlmostEqual(temporal[1], delay[row][col])
                self.assertAlmostEqual(temporal[2], entropy[row][col])

    def test_same_cell_hover_reuses_computed_text(self) -> None:
        self.app.notebook.select(0)
        self.app.update()
        self.app._draw_rf()
        layout = self.app._canvas_layouts["rf"]
        event = SimpleNamespace(
            x=int(float(layout["x0"]) + float(layout["cell"]) * 0.5),
            y=int(float(layout["y0"]) + float(layout["cell"]) * 0.5),
        )
        original = self.app._cell_tooltip_text
        calls = 0

        def counted(*args, **kwargs):
            nonlocal calls
            calls += 1
            return original(*args, **kwargs)

        self.app._cell_tooltip_text = counted
        for _ in range(20):
            self.app._on_canvas_motion("rf", event)
        self.assertEqual(calls, 1)

    def test_destroy_cancels_pending_resize_and_focus_callbacks(self) -> None:
        second = self.app._open_json_window(self.app.data.path)
        self.assertIsNotNone(second)
        assert second is not None
        self.addCleanup(second.destroy)

        callback_errors: list[tuple[object, object, object]] = []
        root = self.app._app_root
        root.report_callback_exception = lambda *exc: callback_errors.append(exc)
        child = self.app
        child._schedule_redraw()
        child._focus_after = child.after_idle(child._focus_active_canvas)
        self.assertIsNotNone(child._redraw_after)
        self.assertIsNotNone(child._focus_after)

        child.destroy()
        self.assertIsNone(child._redraw_after)
        self.assertIsNone(child._focus_after)
        self.app = None
        root.update_idletasks()
        root.update()

        self.assertTrue(second.winfo_exists())
        self.assertEqual(callback_errors, [])

    def test_figure_composer_constructs_and_finishes_background_preview(self) -> None:
        self.app.notebook.select(0)
        tuning = companions_module.TuningCurveData(
            path=self.app.data.path.with_suffix(".tc"),
            curves={unit: tuple(float(i % 30) for i in range(180)) for unit in (7, 8)},
        )
        self.app.data.hd_tuning = lambda _session=None: tuning
        composer = studio_module.FigureExportWindow(figure_composer_module.FigureOutputRequest.capture(self.app))
        self.addCleanup(lambda: composer.winfo_exists() and composer.destroy())
        callback_errors = []
        self.app._app_root.report_callback_exception = lambda *exc: callback_errors.append(exc)

        def finish_preview():
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                self.app.update()
                if (composer._preview_after is None
                        and composer._preview_future is None
                        and composer.page_canvas._image is not None):
                    break
                time.sleep(0.01)
            self.assertEqual(callback_errors, [])
            self.assertEqual(composer.page_canvas._message, "")
            self.assertIsNotNone(composer.page_canvas._photo)
            self.assertEqual(composer.preview_status.cget("text"), "")

        finish_preview()
        original_pixels = composer.page_canvas._image.tobytes()
        composer.view_combo.current(
            composer.available_kinds.index(figure_composer_module.PlotKind.HD_LINE)
        )
        composer._add_plot()
        finish_preview()
        self.assertEqual(len(composer.pages[0]["plots"]), 2)
        self.assertNotEqual(composer.page_canvas._image.tobytes(), original_pixels)
        self.assertEqual(
            [composer.page_canvas.type(item) for item in composer.page_canvas.find_all()].count("image"),
            1,
        )
        composer.geometry("1160x800")
        self.app.update()
        composer._auto_arrange()
        finish_preview()
        composer._show_preview_error(ValueError("injected preview failure"))
        self.assertIsNone(composer.page_canvas._image)
        self.assertIn("injected preview failure", composer.page_canvas._message)
        composer._schedule_preview()
        finish_preview()

    def test_figure_composer_reopens_after_native_and_direct_close(self) -> None:
        studio_module = install_output_workspace(self.app)
        root = self.app._app_root
        callback_errors = []
        previous = None
        with (
            mock.patch.object(studio_module.FigureExportWindow, "_schedule_preview"),
            mock.patch.object(root, "report_callback_exception", side_effect=lambda *exc: callback_errors.append(exc)),
        ):
            for iteration in range(4):
                if iteration % 2:
                    self.app._file_menu.invoke("Export Figures…")
                else:
                    self.app.export_toolbar_button.invoke()
                self.assertEqual(callback_errors, [])
                composer = self.app._figure_export_window
                self.assertIsNotNone(composer)
                self.assertIsNot(composer, previous)
                self.assertTrue(composer.winfo_exists())
                self.app.export_toolbar_button.invoke()
                self.assertIs(self.app._figure_export_window, composer)
                if iteration == 2:
                    composer.destroy()
                else:
                    composer.tk.call(composer.protocol("WM_DELETE_WINDOW"))
                self.assertFalse(composer.winfo_exists())
                self.assertIsNone(self.app._figure_export_window)
                self.assertTrue(self.app.winfo_exists())
                previous = composer

    def test_figure_composer_reopens_after_export_close_guard_finishes(self) -> None:
        studio_module = install_output_workspace(self.app)
        root = self.app._app_root
        future = Future()
        with (
            mock.patch.object(studio_module.FigureExportWindow, "_schedule_preview"),
            mock.patch.object(export_inputs_module._export_executor(root), "submit", return_value=future),
            mock.patch.object(tk_support_module.messagebox, "showinfo") as showinfo,
        ):
            self.app.export_toolbar_button.invoke()
            composer = self.app._figure_export_window
            composer._select_all_units()
            destination = Path(self.directory.name) / "figures.pdf"
            composer.destination_var.set(str(destination))
            composer.export_button.invoke()
            self.assertTrue(composer._export_busy)
            self.assertTrue(export_inputs_module._active_export_jobs(root, self.app))

            composer.tk.call(composer.protocol("WM_DELETE_WINDOW"))
            composer.destroy()
            self.app._close_window()
            self.assertEqual(showinfo.call_count, 3)
            self.assertTrue(self.app.winfo_exists())
            self.assertTrue(composer.winfo_exists())
            self.app.export_toolbar_button.invoke()
            self.assertIs(self.app._figure_export_window, composer)

            future.set_result(SimpleNamespace(page_count=2, destination=destination))
            self.assertEqual(export_inputs_module._active_export_jobs(root, self.app), (future,))
            self.app._close_window()
            self.assertTrue(self.app.winfo_exists())
            deadline = time.monotonic() + 2.0
            while composer._export_busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.005)
            self.assertFalse(composer._export_busy)
            self.assertFalse(export_inputs_module._active_export_jobs(root, self.app))
            composer.tk.call(composer.protocol("WM_DELETE_WINDOW"))
            self.app._file_menu.invoke("Export Figures…")
            replacement = self.app._figure_export_window
            self.assertIsNot(replacement, composer)
            self.assertTrue(replacement.winfo_exists())

    def test_figure_composer_keeps_layout_controls_visible_at_minimum_size(self) -> None:
        with mock.patch.object(studio_module.FigureExportWindow, "_schedule_preview"):
            composer = studio_module.FigureExportWindow(figure_composer_module.FigureOutputRequest.capture(self.app))
        self.addCleanup(lambda: composer.winfo_exists() and composer.destroy())
        composer.maxsize(1050, 680)
        composer.geometry("1050x680")
        self.app.update()
        right = composer.winfo_rootx() + composer.winfo_width()
        bottom = composer.winfo_rooty() + composer.winfo_height()
        for widget in (composer.frame_size_combo, composer.export_button, *composer.page_buttons.winfo_children()):
            self.assertTrue(widget.winfo_ismapped())
            self.assertLessEqual(widget.winfo_rootx() + widget.winfo_width(), right)
            self.assertLessEqual(widget.winfo_rooty() + widget.winfo_height(), bottom)

    def test_figure_composer_keyboard_selection_updates_export_and_preview(self) -> None:
        with mock.patch.object(studio_module.FigureExportWindow, "_schedule_preview") as preview:
            composer = studio_module.FigureExportWindow(figure_composer_module.FigureOutputRequest.capture(self.app))
            self.addCleanup(lambda: composer.winfo_exists() and composer.destroy())
            composer.unit_list.focus_force()
            self.app.update()
            preview.reset_mock()
            for key, selected, current in (
                ("<Down>", (8,), 8),
                ("<Shift-Up>", (7, 8), 7),
                ("<Shift-Down>", (8,), 8),
            ):
                composer.unit_list.event_generate(key)
                self.app.update()
                self.assertEqual(composer._selected_unit_ids(), selected)
                self.assertEqual(composer.current_unit_id, current)
                checked = tuple(
                    unit_id for index, unit_id in enumerate(composer.unit_ids)
                    if composer.unit_list.get(index).startswith("☑")
                )
                self.assertEqual(checked, selected)
            self.assertEqual(preview.call_count, 3)

    def test_figure_composer_mouse_selection_takes_focus_and_preserves_ranges(self) -> None:
        with mock.patch.object(studio_module.FigureExportWindow, "_schedule_preview"):
            composer = studio_module.FigureExportWindow(figure_composer_module.FigureOutputRequest.capture(self.app))
            self.addCleanup(lambda: composer.winfo_exists() and composer.destroy())
            composer.preview_unit_combo.focus_force()
            self.app.update()
            x, y, _width, height = composer.unit_list.bbox(1)
            composer.unit_list.event_generate("<Button-1>", x=x + 2, y=y + height // 2)
            self.app.update()
            self.assertIs(composer.focus_get(), composer.unit_list)
            self.assertEqual(composer._selected_unit_ids(), (7, 8))
            self.assertEqual(composer.current_unit_id, 8)
            composer.unit_list.event_generate("<Up>")
            self.app.update()
            self.assertEqual(composer._selected_unit_ids(), (7,))
            self.assertEqual(composer.current_unit_id, 7)
            composer.unit_list.event_generate("<Shift-Down>")
            self.app.update()
            self.assertEqual(composer._selected_unit_ids(), (7, 8))
            self.assertEqual(composer.current_unit_id, 8)

    def test_compact_waveform_settings_and_unit_selection_drive_live_canvas(self) -> None:
        studio_module = install_output_workspace(self.app)
        self.app._toggle_tuning_collapsed()
        hidden_settings = replace(
            self.app.settings,
            show_waveform=False,
            waveform_channel_mode="same_x_column",
        )
        self.assertTrue(
            self.app._apply_viewer_settings(
                hidden_settings,
                persist=False,
                broadcast=False,
            )
        )
        self.app._app_root._rfm_settings = hidden_settings
        self.app._app_root._rfm_settings_path = (
            Path(self.directory.name) / "waveform-settings.json"
        )

        requests: list[tuple[int, str]] = []

        def waveform_payload(unit_id: int, channel_mode: str) -> dict[str, object]:
            requests.append((unit_id, channel_mode))
            mode_offset = 10.0 if channel_mode == "same_shank" else 0.0
            return {
                "unit_id": unit_id,
                "channel_mode": channel_mode,
                "matrix": tuple(
                    tuple(
                        float(unit_id + row + sample) + mode_offset
                        for sample in range(4)
                    )
                    for row in range(5)
                ),
                "times_ms": (-0.5, -0.25, 0.0, 0.25),
                "channel_labels": tuple(
                    f"{channel_mode} ch {row}" for row in range(5)
                ),
                "best_channel_row": 2,
                "amplitude_limit_uv": 40.0,
                "max_ptp_uv": 80.0,
                "baseline_end_ms": -0.25,
            }

        self.app.data.waveform_plot_payload = waveform_payload  # type: ignore[method-assign]

        def wait_for_payload(key: tuple[int, str]) -> None:
            deadline = __import__("time").monotonic() + 2.0
            while __import__("time").monotonic() < deadline:
                self.app.update()
                if self.app._waveform_payload_key == key:
                    return
            self.fail(f"Timed out waiting for waveform payload {key}")

        settings_value = replace(hidden_settings, show_waveform=True)
        # Exercise the supported minimum window where the responsive layout
        # must not let the compact waveform squeeze HD down to its header.
        self.app.geometry("1120x720")
        self.app.notebook.select(0)
        self.app.update()
        self.assertTrue(
            self.app._apply_viewer_settings(
                settings_value,
                persist=False,
                broadcast=False,
            )
        )
        self.app._app_root._rfm_settings = settings_value
        wait_for_payload((7, "same_x_column"))
        self.assertEqual(self.app._active_tab_key(), "rf")
        self.assertTrue(self.app.waveform_pane.winfo_ismapped())
        self.assertEqual(int(self.app.tuning_curve_section.grid_info()["row"]), 0)
        self.assertIs(self.app.waveform_pane.master, self.app.waveform_host)
        self.assertEqual(int(self.app.waveform_pane.grid_info()["row"]), 0)
        self.assertIs(self.app.cell_label.master, self.app.unit_info_pane)
        self.assertIs(self.app.cell_label.winfo_toplevel(), self.app.inspector_window)
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertGreaterEqual(self.app.waveform_canvas.winfo_height(), 220)
        self.assertEqual(int(self.app.waveform_subtitle_label.grid_info()["row"]), 0)
        self.assertIn(str(self.app.waveform_subtitle_label.cget("wraplength")), ("", "0"))
        self.assertGreaterEqual(
            self.app.waveform_subtitle_label.winfo_width(),
            self.app.waveform_subtitle_label.winfo_reqwidth(),
        )
        self.assertFalse(self.app.tuning_curve_status_label.winfo_ismapped())
        self.assertIn("bin", self.app.cell_label.cget("text"))
        self.assertIn("cluster 7", self.app.unit_stats_label.cget("text"))
        self.assertGreater(len(self.app.canvases["waveform"].find_all()), 20)
        self.assertEqual(
            self.app.waveform_subtitle_label.cget("text"),
            "5 ch · PTP 80 µV",
        )
        self.assertTrue(self.app.waveform_canvas.bind("<Double-Button-1>"))

        self.app._toggle_waveform_zoom()
        self.app.update()
        self.assertTrue(self.app._waveform_zoomed)
        self.assertEqual(self.app.waveform_zoom_overlay.winfo_manager(), "place")
        self.assertTrue(self.app.waveform_zoom_canvas.winfo_ismapped())
        self.assertGreater(
            self.app.waveform_zoom_canvas.winfo_width(),
            self.app.waveform_canvas.winfo_width(),
        )
        self.assertGreater(len(self.app.waveform_zoom_canvas.find_all()), 20)

        self.app._toggle_waveform_zoom()
        self.app.update_idletasks()
        self.assertFalse(self.app._waveform_zoomed)
        self.assertEqual(self.app.waveform_zoom_overlay.winfo_manager(), "")
        self.app._open_waveform_zoom()
        self.app._handle_escape()
        self.assertFalse(self.app._waveform_zoomed)

        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        assert isinstance(settings, settings_window_module.SettingsWindow)
        settings.notebook.select(settings._tab_widget_by_name["Waveform"])
        settings.waveform_channel_mode_var.set("Same shank")
        settings._save()
        self.assertFalse(settings.winfo_exists())

        wait_for_payload((7, "same_shank"))
        self.assertEqual(self.app.waveform_channel_mode_var.get(), "same_shank")
        self.assertEqual(self.app.waveform_subtitle_label.cget("text"), "5 ch · PTP 80 µV")
        saved = json.loads(
            self.app._app_root._rfm_settings_path.read_text(encoding="utf-8")
        )
        self.assertEqual(saved["waveform_channel_mode"], "same_shank")

        self.app.unit_combo.current(1)
        self.app.unit_combo.event_generate("<<ComboboxSelected>>")
        wait_for_payload((8, "same_shank"))
        self.assertEqual(self.app._selected_unit_id_value(), 8)
        self.assertEqual(self.app.waveform_payload["unit_id"], 8)

        with mock.patch.object(studio_module.FigureExportWindow, "_schedule_preview"):
            self.app.export_toolbar_button.invoke()
        composer = self.app._figure_export_window
        self.addCleanup(lambda: composer.winfo_exists() and composer.destroy())
        self.assertIn(gui.PlotKind.WAVEFORM_LOCAL_AVERAGE, composer.available_kinds)
        composer.pages[0]["plots"] = [gui.PlotKind.WAVEFORM_LOCAL_AVERAGE]
        self.assertEqual(
            composer.pages[0]["plots"],
            [gui.PlotKind.WAVEFORM_LOCAL_AVERAGE],
        )
        self.assertEqual(composer.snapshot.waveform_channel_mode, "same_shank")

        request_count = len(requests)
        self.app._open_waveform_zoom()
        hidden = replace(self.app.settings, show_waveform=False)
        self.assertTrue(
            self.app._apply_viewer_settings(
                hidden,
                persist=False,
                broadcast=False,
            )
        )
        self.app.update()
        self.assertFalse(self.app._waveform_zoomed)
        self.assertEqual(self.app.waveform_zoom_overlay.winfo_manager(), "")
        self.assertFalse(self.app.waveform_pane.winfo_ismapped())
        self.app._step_unit(1)
        self.app.update()
        self.assertEqual(len(requests), request_count)

    def test_preview_daemon_worker_cooperatively_cancels_on_close(self) -> None:
        started = threading.Event()
        cancellation_observed = threading.Event()
        root = self.app._app_root
        jobs_before = export_inputs_module._active_export_jobs(root)

        def freeze_until_cancelled(_unit_ids, _raw_pages, cancelled):
            started.set()
            deadline = __import__("time").monotonic() + 2.0
            while not cancelled():
                if __import__("time").monotonic() >= deadline:
                    raise AssertionError("preview cancellation was not delivered")
                __import__("time").sleep(0.005)
            cancellation_observed.set()
            raise RuntimeError("Preview superseded by a newer recipe")

        studio_module = install_output_workspace(self.app)
        with mock.patch.object(
            export_inputs_module,
            "_export_executor",
            side_effect=AssertionError("preview must not use the final-export executor"),
        ):
            composer = studio_module.FigureExportWindow(figure_composer_module.FigureOutputRequest.capture(self.app))
            if composer._preview_after is not None:
                composer.after_cancel(composer._preview_after)
                composer._preview_after = None
            composer.output.prepare_preview = freeze_until_cancelled
            composer._start_preview(composer._preview_generation)
            self.assertTrue(started.wait(timeout=1.0))
            preview_future = composer._preview_future
            self.assertIsNotNone(preview_future)
            self.assertEqual(export_inputs_module._active_export_jobs(root), jobs_before)

            composer.destroy()
            self.assertFalse(composer.winfo_exists())
            self.assertTrue(cancellation_observed.wait(timeout=1.0))
            assert preview_future is not None
            with self.assertRaisesRegex(RuntimeError, "superseded"):
                preview_future.result(timeout=1.0)

        root.update_idletasks()
        root.update()

    def test_registered_export_blocks_close_and_quit_until_result_is_consumed(self) -> None:
        second = self.app._open_json_window(self.app.data.path)
        self.assertIsNotNone(second)
        assert second is not None
        self.addCleanup(second.destroy)
        root = self.app._app_root
        release = threading.Event()
        self.addCleanup(release.set)
        future = export_inputs_module._export_executor(root).submit(release.wait, 2.0)
        export_inputs_module._register_export_job(root, self.app, future)
        self.addCleanup(export_inputs_module._unregister_export_job, root, future)

        with mock.patch.object(tk_support_module.messagebox, "showinfo") as showinfo:
            self.app._close_window()
            self.app._quit_application()
            self.assertTrue(self.app.winfo_exists())
            self.assertTrue(root.winfo_exists())

            release.set()
            self.assertTrue(future.result(timeout=1.0))
            # Completion alone is insufficient: Tk has not consumed/reported the result.
            self.app._close_window()
            self.app._quit_application()
            self.assertTrue(self.app.winfo_exists())
            self.assertTrue(root.winfo_exists())
            self.assertEqual(showinfo.call_count, 4)

            export_inputs_module._unregister_export_job(root, future)
            child = self.app
            child._close_window()
            self.assertFalse(child.winfo_exists())
            self.app = None

            self.assertTrue(second.winfo_exists())
            second._quit_application()

        try:
            root_exists = bool(root.winfo_exists())
        except tk_support_module.tk.TclError:
            root_exists = False
        self.assertFalse(root_exists)

    def test_document_windows_keep_independent_state(self) -> None:
        second = self.app._open_json_window(self.app.data.path)
        self.assertIsNotNone(second)
        assert second is not None
        self.addCleanup(second.destroy)

        self.assertEqual(len(self.app._app_root._rfm_viewer_windows), 2)
        second._step_unit(1)
        self.assertEqual(self.app.unit_idx.get(), 0)
        self.assertEqual(second.unit_idx.get(), 1)

    def test_file_open_always_opens_a_new_window(self) -> None:
        selected_path = self.app.data.path.resolve()
        with (
            mock.patch.object(
                tk_support_module.filedialog,
                "askopenfilename",
                return_value=str(selected_path),
            ),
            mock.patch.object(self.app, "_open_json_window") as opener,
        ):
            self.app._open_json()
        opener.assert_called_once_with(self.app.data.path.resolve())

    def test_display_controls_are_collapsible_in_main_toolbar(self) -> None:
        display_frame = self.app.x_bins_spin.master
        main_panel = self.app.nametowidget(self.app.notebook.winfo_parent())

        self.assertEqual(display_frame.winfo_manager(), "")
        self.assertIs(self.app.y_bins_spin.master, display_frame)
        self.assertIs(self.app.smooth_spin.master, display_frame)
        self.assertIs(display_frame.master.master, main_panel)
        self.app._toggle_display_controls()
        self.assertEqual(display_frame.winfo_manager(), "grid")
        self.assertEqual(int(display_frame.grid_info()["row"]), 1)

    def test_sidebar_has_no_horizontal_separators(self) -> None:
        sidebar = self.app.sidebar_frame
        separator_children = [
            child
            for child in sidebar.winfo_children()
            if child.winfo_class() == "TSeparator"
        ]
        self.assertEqual(separator_children, [])

    def test_sync_picker_modifier_click_selects_multiple_documents(self) -> None:
        peers = [self.app._open_json_window(self.app.data.path) for _ in range(3)]
        for peer in peers:
            self.addCleanup(peer.destroy)
        install_window_sync(self.app)
        picker = self.app.nametowidget(self.app.addon_toolbar_buttons["window_sync"].invoke())
        self.addCleanup(picker.destroy)
        picker.update()
        items = picker.tree.get_children()
        self.assertEqual(len(items), 3)
        self.assertTrue(picker.apply_button.instate(["disabled"]))
        modifier = "Command" if picker.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        for item in (items[0], items[2]):
            x, y, width, height = picker.tree.bbox(item, "file")
            picker.tree.event_generate(f"<{modifier}-Button-1>", x=x + width // 2, y=y + height // 2)
        picker.update()
        self.assertEqual(picker.tree.selection(), (items[0], items[2]))
        picker.apply_button.invoke()
        self.app._step_unit(1)
        self.assertEqual([doc._selected_unit_id for doc in peers], [8, 7, 8])

    def test_basic_all_window_sync_joins_new_tabs_and_resets_with_one_document(self):
        first = self.app
        self.assertTrue(first.basic_sync_button.instate(["disabled"]))
        second = first._open_json_window(first.data.path)
        self.addCleanup(second.destroy)
        self.assertFalse(first.basic_sync_button.instate(["disabled"]))
        first.next_unit_button.invoke()
        self.assertEqual([first._selected_unit_id, second._selected_unit_id], [8, 7])
        first.basic_sync_button.invoke()
        self.assertEqual(second._selected_unit_id, 8)
        tab = second._open_json_window(first.data.path, in_tab=True)
        self.addCleanup(tab.destroy)
        self.assertIs(tab.workspace, second.workspace)
        self.assertIsNot(tab.workspace, first.workspace)
        self.assertEqual(tab._selected_unit_id, 8)
        tab.previous_unit_button.invoke()
        self.assertEqual([doc._selected_unit_id for doc in (first, second, tab)], [7, 7, 7])
        second._cycle_palette()
        self.assertEqual([doc.palette_var.get() for doc in (first, tab)], [second.palette_var.get()] * 2)
        tab.basic_sync_button.invoke()
        first.next_unit_button.invoke()
        self.assertEqual([doc._selected_unit_id for doc in (first, second, tab)], [8, 7, 7])

        first.basic_sync_button.invoke()
        tab.destroy()
        second.destroy()
        self.assertTrue(first.basic_sync_button.instate(["disabled"]))
        replacement = first._open_json_window(first.data.path)
        self.addCleanup(replacement.destroy)
        self.assertEqual([first._selected_unit_id, replacement._selected_unit_id], [8, 7])

    def test_installing_window_sync_replaces_basic_and_removal_restores_its_toggle(self):
        first = self.app
        app = first._app_root._rfm_application
        second, third = [first._open_json_window(first.data.path) for _ in range(2)]
        self.addCleanup(second.destroy)
        self.addCleanup(third.destroy)
        group = app.set_document_group(first.workspace_document, [second.workspace_document])
        first.basic_sync_button.invoke()
        first.next_unit_button.invoke()
        self.assertEqual([doc._selected_unit_id for doc in (first, second, third)], [8, 8, 8])
        install_window_sync(first)
        self.assertFalse(first.basic_sync_button.winfo_manager())
        first.previous_unit_button.invoke()
        self.assertEqual([doc._selected_unit_id for doc in (first, second, third)], [7, 7, 8])
        app.addons.remove(app.addons.installed()["window_sync"])
        app.addons_changed()
        self.assertTrue(first.basic_sync_button.winfo_manager())
        self.assertIs(group, second.workspace_document.tab_group)
        first.next_unit_button.invoke()
        self.assertEqual([doc._selected_unit_id for doc in (first, second, third)], [8, 7, 8])
        second.basic_sync_button.invoke()
        self.assertEqual([doc._selected_unit_id for doc in (first, second, third)], [7, 7, 7])

    def test_window_sync_install_two_groups_uninstall_and_reinstall(self):
        docs = [self.app] + [self.app._open_json_window(self.app.data.path) for _ in range(4)]
        for peer in docs[1:]:
            self.addCleanup(peer.destroy)
        self.assertTrue(all("window_sync" not in doc.addon_toolbar_buttons for doc in docs))
        docs[0]._step_unit(1)
        self.assertEqual([doc._selected_unit_id for doc in docs], [8, 7, 7, 7, 7])

        select_sync_partners(docs[0], [docs[2]])
        select_sync_partners(docs[1], [docs[3]])
        docs[1]._step_unit(1)
        docs[0]._step_unit(-1)
        self.assertEqual([doc._selected_unit_id for doc in docs], [7, 8, 7, 8, 7])
        app = self.app._app_root._rfm_application
        picker = docs[1].nametowidget(docs[1].addon_toolbar_buttons["window_sync"].invoke())
        app.addons.remove(app.addons.installed()["window_sync"])
        app.addons_changed()
        self.assertFalse(picker.winfo_exists())
        self.assertTrue(all("window_sync" not in doc.addon_toolbar_buttons for doc in docs))
        docs[1]._step_unit(-1)
        self.assertEqual([doc._selected_unit_id for doc in docs], [7, 7, 7, 8, 7])

        groups = [doc.workspace_document.tab_group for doc in docs]
        self.assertIs(groups[0], groups[2])
        self.assertIs(groups[1], groups[3])
        self.assertIsNot(groups[0], groups[1])
        self.assertIsNone(groups[4])
        install_window_sync(docs[0])
        self.assertEqual([doc.workspace_document.tab_group for doc in docs], groups)
        docs[0]._step_unit(1)
        self.assertEqual(docs[2]._selected_unit_id, docs[0]._selected_unit_id)
        self.assertEqual(docs[1]._selected_unit_id, docs[3]._selected_unit_id)
        self.assertEqual(docs[4]._selected_unit_id, 7)

    def test_documents_show_their_sync_group(self) -> None:
        second = self.app._open_json_window(self.app.data.path)
        self.assertIsNotNone(second)
        assert second is not None
        self.addCleanup(second.destroy)

        select_sync_partners(self.app, [second])
        self.assertEqual(self.app.addon_toolbar_buttons["window_sync"].cget("text"), "Sync · Group 1…")
        self.assertEqual(second.addon_toolbar_buttons["window_sync"].cget("text"), "Sync · Group 1…")
        self.assertEqual(second.addon_status_label.cget("text"), "")

    def test_paired_filter_settings_reconcile_one_shared_visible_unit(self) -> None:
        payload = current_rf_payload({
            "unitsSpikeCounts": [[[[1], [1]]], [[[0], [1]]]],
            "unitsSpikeCountsSize": [2, 1, 2, 1],
            "unitPool": [7, 8],
            "xPositions": [-1, 1],
            "yPositions": [0],
            "timeBinEdges": [0.0, 0.1],
        })
        path = Path(self.directory.name) / "paired-filter.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        filter_off = replace(
            settings_module.ViewerSettings(),
            rf_sum_start_ms=0.0,
            rf_sum_end_ms=100.0,
            rf_filter_units_with_zero_bins=False,
        )
        self.app._app_root._rfm_settings = filter_off
        self.app._load_json_path(path)
        second = self.app._open_json_window(path)
        self.assertIsNotNone(second)
        assert second is not None
        self.addCleanup(second.destroy)

        select_sync_partners(self.app, [second])
        self.app._set_selected_unit_id(8)
        self.app._publish_pairing_state_if_changed()
        self.assertEqual(second._selected_unit_id_value(), 8)

        filter_on = replace(
            filter_off,
            rf_filter_units_with_zero_bins=True,
            rf_zero_bin_threshold=1,
        )
        self.assertTrue(
            self.app._apply_viewer_settings(
                filter_on,
                persist=False,
                broadcast=True,
            )
        )

        self.assertEqual(self.app._unit_navigation_ids(), [7])
        self.assertEqual(second._unit_navigation_ids(), [7])
        self.assertEqual(self.app._selected_unit_id_value(), 7)
        self.assertEqual(second._selected_unit_id_value(), 7)

    def test_pairing_status_warns_when_unit_lists_differ(self) -> None:
        payload = json.loads(self.app.data.path.read_text(encoding="utf-8"))
        payload["unitPool"] = [7, 9]
        different_path = Path(self.directory.name) / "different-units.json"
        different_path.write_text(json.dumps(payload), encoding="utf-8")

        second = self.app._open_json_window(different_path)
        self.assertIsNotNone(second)
        assert second is not None
        self.addCleanup(second.destroy)

        select_sync_partners(self.app, [second])
        self.assertIn("Unit lists differ", self.app.addon_status_label.cget("text"))
        self.assertIn("Unit lists differ", second.addon_status_label.cget("text"))

    def test_pairing_navigates_union_and_shows_na_for_missing_units(self) -> None:
        def write_units(name: str, unit_ids: list[int]) -> Path:
            n_bins = 30
            payload = current_rf_payload({
                "unitsSpikeCounts": [
                    [
                        [
                            [(unit + x + y + bin_idx) % 4 for bin_idx in range(n_bins)]
                            for x in range(3)
                        ]
                        for y in range(2)
                    ]
                    for unit in range(len(unit_ids))
                ],
                "unitsSpikeCountsSize": [len(unit_ids), 2, 3, n_bins],
                "unitPool": unit_ids,
                "xPositions": [-1, 0, 1],
                "yPositions": [-1, 1],
                "timeBinEdges": [index * 0.001 for index in range(n_bins + 1)],
            })
            path = Path(self.directory.name) / name
            path.write_text(json.dumps(payload), encoding="utf-8")
            return path

        main_path = write_units("main.json", [1, 3, 5, 7])
        sync_one_path = write_units("sync-one.json", [1, 3, 5, 6, 7])
        sync_two_path = write_units("sync-two.json", [2, 3, 5, 7])
        self.app._load_json_path(main_path)
        sync_one = self.app._open_json_window(sync_one_path)
        sync_two = self.app._open_json_window(sync_two_path)
        self.assertIsNotNone(sync_one)
        self.assertIsNotNone(sync_two)
        assert sync_one is not None and sync_two is not None
        self.addCleanup(sync_one.destroy)
        self.addCleanup(sync_two.destroy)

        select_sync_partners(self.app, [sync_one, sync_two])
        self.assertEqual(self.app._unit_combo_unit_ids, [1, 2, 3, 5, 6, 7])

        self.app._step_unit(1)
        self.assertIsNone(self.app.workspace_document.displayed_rf_map())
        self.assertEqual(self.app.workspace_document.recording_context().selected_unit_id, 2)
        self.assertEqual(sync_two.workspace_document.displayed_rf_map().unit_id, 2)
        self.assertEqual(
            [
                self.app._selected_unit_id,
                sync_one._selected_unit_id,
                sync_two._selected_unit_id,
            ],
            [2, 2, 2],
        )
        self.assertEqual(
            [self.app.unit_idx.get(), sync_one.unit_idx.get(), sync_two.unit_idx.get()],
            [-1, -1, 0],
        )
        self.assertIn("Unit N/A / cluster 2", self.app.header_label.cget("text"))
        self.assertIn("Unit N/A / cluster 2", sync_one.header_label.cget("text"))
        self.app._clear_hover()
        self.assertIn("N/A: cluster 2", self.app.status_label.cget("text"))

        self.app._step_unit(1)
        self.assertEqual(
            [self.app.unit_idx.get(), sync_one.unit_idx.get(), sync_two.unit_idx.get()],
            [1, 1, 1],
        )

    def test_arrow_keys_control_units_and_timeline_bin(self) -> None:
        event = SimpleNamespace(widget=self.app.canvases["timeline"])
        initial_rf_range = (
            self.app.range_start_ms_var.get(),
            self.app.range_end_ms_var.get(),
        )
        initial_rf_matrix = self.app._current_matrix()

        self.app._run_navigation_shortcut(event, self.app._step_unit, -1)
        self.assertEqual(self.app.unit_idx.get(), 1)
        self.app._run_navigation_shortcut(event, self.app._step_unit, 1)
        self.assertEqual(self.app.unit_idx.get(), 0)

        self.app.bin_var.set(5)
        self.app._run_navigation_shortcut(event, self.app._step_timeline_bin, -1)
        self.assertEqual(self.app.bin_var.get(), 4)
        self.assertEqual((self.app.range_start_var.get(), self.app.range_end_var.get()), (4, 4))
        self.app._run_navigation_shortcut(event, self.app._step_timeline_bin, 1)
        self.assertEqual(self.app.bin_var.get(), 5)
        self.assertEqual(
            (self.app.range_start_ms_var.get(), self.app.range_end_ms_var.get()),
            initial_rf_range,
        )
        self.assertEqual(self.app._current_matrix(), initial_rf_matrix)

    def test_navigation_keys_work_with_plot_tab_and_toolbar_focus(self) -> None:
        for widget in (
            self.app.canvases["timeline"], self.app.notebook, self.app.next_unit_button,
        ):
            with self.subTest(widget=widget.winfo_class()):
                self.app._select_tab(2)
                widget.focus_force()
                self.app.update()
                widget.event_generate("<KeyPress-Right>")
                self.app.update()
                self.assertEqual(self.app.unit_idx.get(), 1)
                self.assertEqual(self.app._active_tab_key(), "timeline")
                widget.event_generate("<KeyPress-Left>")
                self.app.update()
                self.assertEqual(self.app.unit_idx.get(), 0)
                self.assertEqual(self.app._active_tab_key(), "timeline")

                self.app.bin_var.set(5)
                widget.event_generate("<KeyPress-Up>")
                self.app.update()
                self.assertEqual(self.app.bin_var.get(), 4)
                widget.event_generate("<KeyPress-Down>")
                self.app.update()
                self.assertEqual(self.app.bin_var.get(), 5)

        self.app.notebook.focus_force()
        self.app.update()
        for key, tab in (("1", "rf"), ("2", "delay"), ("3", "timeline")):
            self.app.notebook.event_generate(f"<KeyPress-{key}>")
            self.app.update()
            self.assertEqual(self.app._active_tab_key(), tab)

    def test_resolution_shortcuts_agree_with_navigate_menu(self) -> None:
        for widget in (self.app.canvases["timeline"], self.app.notebook):
            widget.focus_force()
            self.app.update()
            for sequence, label in (
                ("<less>", "Decrease Time Resolution"),
                ("<Shift-comma>", "Decrease Time Resolution"),
                ("<greater>", "Increase Time Resolution"),
                ("<Shift-period>", "Increase Time Resolution"),
            ):
                with self.subTest(widget=widget.winfo_class(), sequence=sequence):
                    self.app.time_res_ms_var.set("5")
                    self.app._navigate_menu.invoke(label)
                    expected = self.app.time_res_ms_var.get()
                    self.app.time_res_ms_var.set("5")
                    widget.event_generate(sequence)
                    self.app.update()
                    self.assertEqual(self.app.time_res_ms_var.get(), expected)

    def test_irregular_time_resolution_can_cover_the_full_physical_axis(self) -> None:
        path = Path(self.directory.name) / "irregular-time.json"
        path.write_text(json.dumps(current_rf_payload({
            "unitsSpikeCounts": [[[[5, 8, 3]]]],
            "unitsSpikeCountsSize": [1, 1, 1, 3],
            "unitPool": [7],
            "xPositions": [0],
            "yPositions": [0],
            "timeBinEdges": [0.0, 0.01, 0.03, 0.04],
        })), encoding="utf-8")
        self.app._load_json_path(path)
        for requested in ("40", "100"):
            self.app.time_res_ms_var.set(requested)
            self.app._on_time_resolution_changed()
            self.assertEqual(self.app.time_res_ms_var.get(), "40")
            self.assertEqual(self.app._time_groups(), ((0, 2),))
            self.assertEqual(self.app._time_group_bounds_ms(0), (0.0, 40.0))
        self.app.time_res_ms_var.set("30")
        self.app._on_time_resolution_changed()
        self.assertEqual(self.app._time_groups(), ((0, 1), (2, 2)))
        self.app._step_time_resolution(1.0)
        self.assertEqual(self.app.time_res_ms_var.get(), "40")
        self.assertEqual(self.app._time_groups(), ((0, 2),))

    def test_caps_lock_preserves_letter_shortcuts_and_shift_selects_palette(self) -> None:
        self.app.notebook.focus_force()
        self.app.update()
        for key, variable in (
            ("f", self.app.flip_y_var),
            ("d", self.app.display_expanded_var),
            ("p", self.app.polar_layout_var),
        ):
            with self.subTest(key=key):
                before = variable.get()
                self.app.notebook.event_generate("<KeyPress>", keysym=key, state=0x0002)
                self.app.update()
                self.assertNotEqual(variable.get(), before)
        self.assertEqual(self.app.palette_var.get(), "Gray")
        for state in (0x0001, 0x0003):
            with self.subTest(state=state):
                self.app.palette_var.set("Gray")
                before = self.app.polar_layout_var.get()
                self.app.notebook.event_generate("<KeyPress-p>", state=state)
                self.app.update()
                self.assertEqual(self.app.palette_var.get(), "Viridis")
                self.assertEqual(self.app.polar_layout_var.get(), before)

    def test_caps_lock_preserves_open_export_and_close_shortcuts(self) -> None:
        canvas = self.app.canvases["timeline"]
        canvas.focus_force()
        self.app.update()
        primary = "Command" if sys.platform == "darwin" else "Control"
        primary_state = 0x0008 if primary == "Command" else 0x0004
        for lock_state in (0, 0x0002):
            for key, action_name in (
                ("o", "_open_json"), ("e", "_open_figure_exporter"),
                ("w", "_close_window"),
            ):
                with self.subTest(key=key, lock_state=lock_state):
                    with mock.patch.object(self.app, action_name) as action:
                        canvas.event_generate("<KeyPress>", keysym=key, state=primary_state | lock_state)
                        self.app.update()
                        action.assert_called_once_with()
            with self.subTest(key="Shift+e", lock_state=lock_state):
                with (
                    mock.patch.object(self.app, "_export_current_matrix") as matrix,
                    mock.patch.object(self.app, "_open_figure_exporter") as figure,
                ):
                    canvas.event_generate("<KeyPress>", keysym="e", state=primary_state | lock_state | 0x0001)
                    self.app.update()
                    matrix.assert_called_once_with()
                    figure.assert_not_called()

    def test_native_arrow_flags_work_through_tk_bindings(self) -> None:
        # Windows uses an extended-key flag for arrows and Mod1 for NumLock;
        # Cocoa uses keypad/function flags, while X11 uses Mod2 for NumLock.
        state = {"aqua": 0x0060, "win32": 0x40008, "x11": 0x0010}[
            self.app.tk.call("tk", "windowingsystem")
        ]
        self.app.notebook.focus_force()
        self.app.update()
        self.app.notebook.event_generate("<KeyPress-Right>", state=state)
        self.app.update()
        self.assertEqual(self.app.unit_idx.get(), 1)
        self.app.bin_var.set(5)
        self.app.notebook.event_generate("<KeyPress-Up>", state=state)
        self.app.update()
        self.assertEqual(self.app.bin_var.get(), 4)

    @unittest.skipUnless(sys.platform == "win32", "requires native Windows keyboard input")
    def test_native_windows_navigation_shortcuts_and_editable_text(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        user32.keybd_event.argtypes = (wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t)

        def await_event(condition):
            deadline = time.monotonic() + 3
            while not condition() and time.monotonic() < deadline:
                self.app.update()
                time.sleep(0.01)
            self.assertTrue(condition())

        def press(widget, *keys):
            window = widget.winfo_toplevel()
            window.lift()
            hwnd = user32.GetAncestor(window.winfo_id(), 2)  # GA_ROOT
            user32.SetForegroundWindow(hwnd)
            widget.focus_force()
            self.app.update()
            # Inject only after proving the test window owns the active desktop.
            self.assertEqual(user32.GetForegroundWindow(), hwnd)
            for key in keys:
                scan = user32.MapVirtualKeyW(key, 0)
                user32.keybd_event(key, scan, 1 if key == 0x27 else 0, 0)
            for key in reversed(keys):
                scan = user32.MapVirtualKeyW(key, 0)
                user32.keybd_event(key, scan, 3 if key == 0x27 else 2, 0)

        self.app.unit_idx.set(0)
        press(self.app.notebook, 0x27)  # extended Right arrow
        await_event(lambda: self.app.unit_idx.get() == 1)

        editor = self.app.time_res_spin
        editor.set("8")
        editor.selection_range(0, "end")
        selected_tab = self.app.notebook.select()
        press(editor, ord("1"))
        await_event(lambda: editor.get() == "1")
        self.assertEqual(self.app.notebook.select(), selected_tab)

        root = self.app._app_root
        press(self.app.notebook, 0x11, 0xBC)  # Ctrl+comma opens Settings
        await_event(lambda: root._rfm_settings_window is not None)
        press(root._rfm_settings_window, 0x11, ord("W"))
        await_event(lambda: root._rfm_settings_window is None)

    @unittest.skipUnless(sys.platform == "darwin", "requires Cocoa key events")
    def test_native_macos_keys_reach_the_document_after_opening(self) -> None:
        # Cocoa retains the process's first Tcl interpreter for native menus.
        # The suite destroys Tk roots between tests; use the app's real lifecycle
        # (one interpreter per process) for native event dispatch.
        # Nine captures and the reload, layout, and fullscreen waits allow
        # 140 seconds in total, before process startup and Cocoa event dispatch.
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("macos_viewer_smoke.py")),
             str(self.app.data.path)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_new_document_focuses_its_visible_plot_and_accepts_shortcuts(self) -> None:
        for tab in ("rf", "delay", "timeline"):
            with self.subTest(tab=tab):
                self.app._app_root._rfm_settings = replace(self.app.settings, default_viewer_tab=tab)
                child = gui.RFMViewer(
                    rf_model_module.RFMappingData(self.app.data.path), master=self.app._app_root,
                )
                try:
                    self.app.update()
                    self.assertIs(child.focus_get(), child.canvases[tab])
                    self.assertTrue(child.focus_get().winfo_ismapped())
                    child.event_generate("<KeyPress-p>")
                    child.update()
                    self.assertTrue(child.polar_layout_var.get())
                    primary = "Command" if child.tk.call("tk", "windowingsystem") == "aqua" else "Control"
                    with mock.patch.object(child, "_open_figure_exporter") as export:
                        child.event_generate(f"<{primary}-e>")
                        child.update()
                        export.assert_called_once_with()
                finally:
                    child.destroy()

    def test_clicking_viewer_controls_leaves_text_editing_focus(self) -> None:
        self.app._select_tab(0)
        self._show_waveform_fixture()
        self.app.update()
        for widget in (self.app.next_unit_button, self.app.canvases["rf"], self.app.waveform_canvas):
            with self.subTest(widget=widget.winfo_class()):
                self.app.range_start_spin.focus_force()
                self.app.update()
                widget.event_generate("<Button-1>", x=3, y=3)
                widget.event_generate("<ButtonRelease-1>", x=3, y=3)
                self.app.update()
                self.assertIs(self.app.focus_get(), widget)
                self.app.polar_layout_var.set(False)
                widget.event_generate("<KeyPress-p>")
                self.app.update()
                self.assertTrue(self.app.polar_layout_var.get())

    def test_modified_keys_do_not_trigger_plain_view_shortcuts(self) -> None:
        modifiers = ["Control", "Alt"]
        if self.app.tk.call("tk", "windowingsystem") == "aqua":
            modifiers.extend(("Command", "Option"))
        for widget in (self.app.canvases["timeline"], self.app.notebook):
            widget.focus_force()
            self.app.update()
            for modifier in modifiers:
                for key in ("f", "p", "P", "d", "minus", "3", "bracketright"):
                    with self.subTest(widget=widget.winfo_class(), modifier=modifier, key=key):
                        before = (
                            self.app.flip_y_var.get(), self.app.polar_layout_var.get(),
                            self.app.palette_var.get(), self.app.display_expanded_var.get(),
                            self.app.rf_subtract_var.get(), self.app._active_tab_key(),
                            self.app.unit_idx.get(),
                        )
                        widget.event_generate(f"<{modifier}-KeyPress-{key}>")
                        self.app.update()
                        after = (
                            self.app.flip_y_var.get(), self.app.polar_layout_var.get(),
                            self.app.palette_var.get(), self.app.display_expanded_var.get(),
                            self.app.rf_subtract_var.get(), self.app._active_tab_key(),
                            self.app.unit_idx.get(),
                        )
                        self.assertEqual(after, before)

    def test_navigation_keys_preserve_entry_editing_and_window_scope(self) -> None:
        self.app._select_tab(0)
        # Map the RF controls before requesting native keyboard focus.
        self.app.update()
        entry = self.app.range_start_spin
        entry.focus_force()
        self.app.update()
        self.assertIs(self.app.focus_get(), entry)
        entry.delete(0, "end")
        for key in ("minus", "1", "0"):
            entry.event_generate(f"<KeyPress-{key}>")
        entry.icursor("end")
        entry.event_generate("<KeyPress-Left>")
        self.app._draw_active_tab()
        self.app.update()
        self.assertEqual(entry.get(), "-10")
        self.assertEqual(entry.index("insert"), 2)
        self.assertEqual(self.app.unit_idx.get(), 0)
        self.assertFalse(self.app.rf_subtract_var.get())

        other = gui.RFMViewer(rf_model_module.RFMappingData(self.app.data.path), master=self.app._app_root)
        self.addCleanup(other.destroy)
        self.app.update()
        other.notebook.focus_force()
        self.app.update()
        other.notebook.event_generate("<KeyPress-Right>")
        self.app.update()
        self.assertEqual(other.unit_idx.get(), 1)
        self.assertEqual(self.app.unit_idx.get(), 0)

    def test_rf_redraw_preserves_uncommitted_time_fields(self) -> None:
        self.app._select_tab(0)
        self.app._toggle_rf_subtraction()
        self.app.update()
        variables = (
            self.app.range_start_ms_var, self.app.range_end_ms_var,
            self.app.subtract_start_ms_var, self.app.subtract_end_ms_var,
        )
        typed = ("-", "31.2", "-10", "17.")
        for variable, value in zip(variables, typed):
            variable.set(value)
        self.app._draw_active_tab()
        self.assertEqual(tuple(variable.get() for variable in variables), typed)
        self.app._on_range_changed()
        self.assertEqual(tuple(variable.get() for variable in variables), ("0", "30", "0", "17"))

    def test_shift_comma_and_period_adjust_resolution_one_ms(self) -> None:
        event = SimpleNamespace(widget=self.app.canvases["timeline"])
        self.app.time_res_ms_var.set("5")

        self.app._run_navigation_shortcut(event, self.app._step_time_resolution, -1.0)
        self.assertEqual(float(self.app.time_res_ms_var.get()), 4.0)
        self.app._run_navigation_shortcut(event, self.app._step_time_resolution, 1.0)
        self.assertEqual(float(self.app.time_res_ms_var.get()), 5.0)

    def test_navigation_shortcuts_do_not_override_text_editing(self) -> None:
        event = SimpleNamespace(widget=self.app.time_res_spin)
        result = self.app._run_navigation_shortcut(event, self.app._step_unit, 1)
        self.assertIsNone(result)
        self.assertEqual(self.app.unit_idx.get(), 0)

    def test_view_shortcuts_switch_tabs_flip_y_toggle_polar_and_cycle_palette(self) -> None:
        event = SimpleNamespace(widget=self.app.canvases["rf"])
        self.app._run_navigation_shortcut(event, self.app._select_tab, 2)
        self.assertEqual(self.app._active_tab_key(), "timeline")

        self.assertFalse(self.app.flip_y_var.get())
        self.app._run_navigation_shortcut(event, self.app._toggle_flip_y)
        self.assertTrue(self.app.flip_y_var.get())

        self.app._select_tab(0)
        self.app.polar_layout_var.set(False)
        self.app._run_navigation_shortcut(event, self.app._toggle_polar_layout)
        self.assertTrue(self.app.polar_layout_var.get())
        self.assertEqual(self.app._active_tab_key(), "rf")

        self.app.polar_layout_var.set(False)
        self.assertEqual(
            self.app.notebook.bindtags()[0],
            str(self.app.notebook),
        )
        self.assertTrue(self.app.notebook.bind("<KeyPress-p>"))
        notebook_event = SimpleNamespace(widget=self.app.notebook)
        result = self.app._run_navigation_shortcut(
            notebook_event,
            self.app._toggle_polar_layout,
        )
        self.assertEqual(result, "break")
        self.assertTrue(self.app.polar_layout_var.get())
        self.assertEqual(self.app._active_tab_key(), "rf")

        self.app.palette_var.set("Gray")
        self.app._run_navigation_shortcut(event, self.app._cycle_palette)
        self.assertEqual(self.app.palette_var.get(), "Viridis")

    def test_p_shortcuts_work_after_using_plot_tabs_toolbar_and_unit_picker(self) -> None:
        self.app._select_tab(0)
        self.app.update()
        for widget in (
            self.app.canvases["rf"], self.app.notebook, self.app.next_unit_button,
            self.app.unit_combo, self.app.value_mode_combo,
        ):
            with self.subTest(widget=str(widget)):
                self.app.polar_layout_var.set(False)
                self.app.palette_var.set("Gray")
                widget.focus_force()
                self.app.update()
                widget.event_generate("<KeyPress-p>")
                self.app.update()
                self.assertTrue(self.app.polar_layout_var.get())
                self.assertEqual(self.app._canvas_layouts["rf"]["geometry"], "polar")
                self.assertEqual(self.app.palette_var.get(), "Gray")

                widget.event_generate("<KeyPress-p>")
                self.app.update()
                self.assertFalse(self.app.polar_layout_var.get())
                self.assertEqual(self.app._canvas_layouts["rf"]["geometry"], "rectangle")
                for sequence in ("<Shift-KeyPress-p>", "<Shift-KeyPress-P>"):
                    self.app.palette_var.set("Gray")
                    widget.event_generate(sequence)
                    self.app.update()
                    self.assertEqual(self.app.palette_var.get(), "Viridis")
                    self.assertFalse(self.app.polar_layout_var.get())
                self.assertEqual(self.app._active_tab_key(), "rf")
                self.assertEqual(self.app.unit_idx.get(), 0)

    def test_p_shortcuts_preserve_text_entry_and_native_chooser_navigation(self) -> None:
        self.app._select_tab(0)
        editable_combo = tk_support_module.ttk.Combobox(self.app, state="normal")
        editable_combo.place(x=0, y=0)
        self.addCleanup(editable_combo.destroy)
        for widget in (self.app.range_start_spin, editable_combo):
            widget.focus_force()
            self.app.update()
            widget.delete(0, "end")
            widget.event_generate("<KeyPress-p>")
            widget.event_generate("<Shift-KeyPress-p>")
            self.app.update()
            self.assertEqual(widget.get(), "pP")
            self.assertFalse(self.app.polar_layout_var.get())
            self.assertEqual(self.app.palette_var.get(), "Gray")

        self.app.unit_combo.focus_force()
        self.app.update()
        self.app.bin_var.set(5)
        for key in ("Left", "Right", "Up", "Escape"):
            self.app.unit_combo.event_generate(f"<KeyPress-{key}>")
            self.app.update()
            self.assertEqual(self.app.unit_idx.get(), 0)
            self.assertEqual(self.app.bin_var.get(), 5)
        # A posted chooser keeps its own key handling until it is dismissed.
        self.app.unit_combo.state(["pressed"])
        self.app.unit_combo.event_generate("<KeyPress-p>")
        self.app.unit_combo.event_generate("<Shift-KeyPress-p>")
        self.app.update()
        self.assertFalse(self.app.polar_layout_var.get())
        self.assertEqual(self.app.palette_var.get(), "Gray")
        self.app.unit_combo.state(["!pressed"])

    def test_matrix_csv_protects_inputs_of_open_and_loading_documents(self) -> None:
        directory = Path(self.directory.name)
        peer_path = directory / "peer.json"
        peer_path.write_bytes(self.app.data.path.read_bytes())
        peer = gui.RFMViewer(rf_model_module.RFMappingData(peer_path), master=self.app._app_root)
        positions = directory / "positions.csv"
        positions.write_text("unit_index,unit_id,x_um,y_um\n0,7,10,20\n", encoding="utf-8")
        peer.data.attach_probe_geometry(positions)
        alias = directory / "positions-alias.csv"
        alias.hardlink_to(positions)

        opening = directory / "opening.rfmap"
        opening.write_bytes(peer_path.read_bytes())
        loading = gui.RFMViewer(startup_path=opening, master=self.app._app_root)
        queued = directory / "queued.tc"
        queued.write_text('{"7": [1, 2]}', encoding="utf-8")
        loading._open_external_companion(queued)

        for path in (peer_path, positions, alias, opening, queued):
            with self.subTest(path=path.name):
                before = path.read_bytes()
                with (
                    mock.patch.object(tk_support_module.filedialog, "asksaveasfilename", return_value=str(path)),
                    mock.patch.object(tk_support_module.messagebox, "showerror") as error,
                    mock.patch.object(tk_support_module.messagebox, "showinfo") as info,
                ):
                    self.app._export_current_matrix()
                self.assertIn("loaded recording inputs", error.call_args.args[1])
                info.assert_not_called()
                self.assertEqual(path.read_bytes(), before)

    def test_matrix_csv_rechecks_open_inputs_before_publication(self) -> None:
        destination = Path(self.directory.name) / "newly-attached.csv"
        before = b"unit_index,unit_id,x_um,y_um\n0,7,10,20\n"
        destination.write_bytes(before)
        peer = gui.RFMViewer(rf_model_module.RFMappingData(self.app.data.path), master=self.app._app_root)
        publish = gui._atomic_write_csv

        def attach_then_publish(path, write, *, before_publish):
            peer.data.attach_probe_geometry(destination)
            publish(path, write, before_publish=before_publish)

        with (
            mock.patch.object(tk_support_module.filedialog, "asksaveasfilename", return_value=str(destination)),
            mock.patch.object(gui, "_atomic_write_csv", side_effect=attach_then_publish) as staged,
            mock.patch.object(tk_support_module.messagebox, "showerror") as error,
            mock.patch.object(tk_support_module.messagebox, "showinfo") as info,
        ):
            self.app._export_current_matrix()
        staged.assert_called_once()
        self.assertIn("loaded recording inputs", error.call_args.args[1])
        info.assert_not_called()
        self.assertEqual(destination.read_bytes(), before)

    def test_export_records_displayed_rate_and_units(self) -> None:
        destination = Path(self.directory.name) / "rate.csv"
        original_ask = tk_support_module.filedialog.asksaveasfilename
        original_info = tk_support_module.messagebox.showinfo
        self.addCleanup(setattr, tk_support_module.filedialog, "asksaveasfilename", original_ask)
        self.addCleanup(setattr, tk_support_module.messagebox, "showinfo", original_info)

        def choose_destination(**options):
            self.assertIs(options["parent"], self.app)
            return str(destination)

        tk_support_module.filedialog.asksaveasfilename = choose_destination
        tk_support_module.messagebox.showinfo = lambda *_args, **_kwargs: None

        self.app.value_mode_var.set(constants_module.VALUE_MODE_RATE)
        expected = self.app._current_matrix()[0][0]
        self.app._export_current_matrix()

        with destination.open(newline="", encoding="utf-8") as file:
            first = next(csv.DictReader(file))
        self.assertEqual(first["value_mode"], constants_module.VALUE_MODE_RATE)
        self.assertEqual(first["value_unit"], "Hz")
        self.assertEqual(first["occupancy_time_sec_min"], "1.0")
        self.assertAlmostEqual(float(first["value"]), expected)


    def test_app_level_help_and_resolution_actions_live_in_menus(self) -> None:
        navigate_entries = {
            self.app._navigate_menu.entrycget(index, "label"): self.app._navigate_menu.entrycget(
                index, "accelerator"
            )
            for index in range(self.app._navigate_menu.index("end") + 1)
            if self.app._navigate_menu.type(index) == "command"
        }
        self.assertEqual(navigate_entries["Decrease Time Resolution"], "⇧,")
        self.assertEqual(navigate_entries["Increase Time Resolution"], "⇧.")
        self.assertNotIn("Decrease Time Resolution 1 ms", navigate_entries)
        self.assertNotIn("Increase Time Resolution 1 ms", navigate_entries)

        help_labels = [
            self.app._help_menu.entrycget(index, "label")
            for index in range(self.app._help_menu.index("end") + 1)
            if self.app._help_menu.type(index) == "command"
        ]
        self.assertEqual(self.app._help_menu.winfo_name(), "help")
        self.assertEqual(help_labels, ["Keyboard Shortcuts", "Support Documentation", "About RF Map Viewer"])

        sidebar_text = [
            str(child.cget("text"))
            for child in self.app.sidebar_panel.winfo_children()
            if "text" in child.keys()
        ]
        self.assertFalse(any("all shortcuts" in text for text in sidebar_text))

    def test_background_startup_decode_keeps_tk_heartbeat_responsive(self) -> None:
        startup_path = Path(self.directory.name) / "slow.json"
        startup_path.write_text("{}", encoding="utf-8")
        heartbeat: list[float] = []

        def slow_decode(_path: Path) -> rf_model_module.RFMappingData:
            time.sleep(0.14)
            return self.app.data

        with mock.patch.object(gui, "RFMappingData", side_effect=slow_decode):
            viewer = gui.RFMViewer(startup_path=startup_path, master=self.app._app_root)
            self.addCleanup(viewer.destroy)
            viewer._cancel_startup_callback()
            viewer._startup_after = viewer.after_idle(
                lambda: viewer._load_startup_document(startup_path)
            )
            viewer.after(15, lambda: heartbeat.append(time.perf_counter()))
            deadline = time.perf_counter() + 2.0
            while not viewer._viewer_ready and time.perf_counter() < deadline:
                viewer.update()
                time.sleep(0.004)

        self.assertTrue(viewer._viewer_ready)
        self.assertTrue(heartbeat, "Tk callback did not run while RF data decoded")
        self.assertIsNone(viewer._startup_loading_frame)

    def test_rf_companion_stack_follows_independent_visibility_settings(self) -> None:
        self.app.notebook.select(0)
        self.app._toggle_tuning_collapsed()
        self._show_waveform_fixture()
        self.app.update()
        initial_rf_width = self.app.rf_map_pane.winfo_width()
        self.assertTrue(self.app.tuning_curve_pane.winfo_ismapped())
        self.assertTrue(self.app.tuning_curve_section.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertTrue(self.app.waveform_pane.winfo_ismapped())
        self.assertEqual(int(self.app.tuning_curve_section.grid_info()["row"]), 0)
        self.assertIs(self.app.waveform_pane.master, self.app.waveform_host)
        self.assertEqual(int(self.app.waveform_pane.grid_info()["row"]), 0)
        self.assertGreater(
            initial_rf_width,
            self.app.tuning_curve_pane.winfo_width(),
        )

        waveform_only = replace(
            self.app.settings,
            show_tuning_curve=False,
            auto_load_tuning_curve=False,
            show_waveform=True,
        )
        self.assertTrue(
            self.app._apply_viewer_settings(
                waveform_only,
                persist=False,
                broadcast=False,
            )
        )
        self.app.update()
        self.assertFalse(self.app.tuning_curve_pane.winfo_ismapped())
        self.assertFalse(self.app.tuning_curve_section.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertTrue(self.app.waveform_pane.winfo_ismapped())
        self.assertEqual(int(self.app.waveform_pane.grid_info()["row"]), 0)

        hidden = replace(waveform_only, show_waveform=False)
        self.assertTrue(
            self.app._apply_viewer_settings(
                hidden,
                persist=False,
                broadcast=False,
            )
        )
        self.app.update()
        self.assertFalse(self.app.tuning_curve_pane.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertGreater(self.app.rf_map_pane.winfo_width(), initial_rf_width)

        tuning_only = replace(hidden, show_tuning_curve=True)
        self.assertTrue(
            self.app._apply_viewer_settings(
                tuning_only,
                persist=False,
                broadcast=False,
            )
        )
        self.app.update()
        self.assertTrue(self.app.tuning_curve_pane.winfo_ismapped())
        self.assertTrue(self.app.tuning_curve_section.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertFalse(self.app.waveform_pane.winfo_ismapped())

        shown = replace(tuning_only, show_waveform=True)
        self.assertTrue(
            self.app._apply_viewer_settings(
                shown,
                persist=False,
                broadcast=False,
            )
        )
        self._show_waveform_fixture()
        self.app.update()
        self.assertTrue(self.app.tuning_curve_section.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertTrue(self.app.waveform_pane.winfo_ismapped())

    def test_narrow_window_keeps_tuning_beside_rf_and_inspector_separate(self) -> None:
        self.app.notebook.select(0)
        self.app._toggle_tuning_collapsed()
        self._show_waveform_fixture()
        self.app.geometry("1120x720")
        self.app.update()
        self.assertEqual(int(self.app.tuning_curve_pane.grid_info()["row"]), 0)
        self.assertEqual(int(self.app.tuning_curve_pane.grid_info()["column"]), 1)
        self.assertIs(self.app.unit_info_pane.winfo_toplevel(), self.app.inspector_window)
        self.assertNotIn(self.app.unit_info_pane, self.app.rf_split_container.winfo_children())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertEqual(self.app.tuning_curve_pane.winfo_height(), self.app.rf_map_pane.winfo_height())
        self.app.selected_cell = (0, 1, 0, 1)
        self.app._update_cell_label()
        self.app._show_inspector()
        self.app.inspector_window.notebook.select(0)
        self.app.update()
        self.assertGreaterEqual(
            self.app.unit_stats_label.winfo_width(),
            self.app.unit_stats_label.winfo_reqwidth(),
        )
        self.assertIs(self.app.cell_label.master, self.app.unit_info_pane)
        self.assertTrue(self.app.inspector_window.winfo_ismapped())

        stacked = replace(self.app.settings, tuning_layout="Stacked")
        self.assertTrue(
            self.app._apply_viewer_settings(
                stacked,
                persist=False,
                broadcast=False,
            )
        )
        self.app.update()
        self.assertEqual(int(self.app.tuning_curve_pane.grid_info()["row"]), 1)
        self.assertEqual(int(self.app.tuning_curve_pane.grid_info()["column"]), 0)
        self.assertGreaterEqual(self.app.tuning_curve_canvas.winfo_height(), 180)

    def test_missing_tuning_curve_has_a_real_attach_action(self) -> None:
        self.app.notebook.select(0)
        self.app._toggle_tuning_collapsed()
        self.app.tuning_curve_data = None
        self.app._tuning_curve_error = None
        self.app._draw_tuning_curve()

        text = "\n".join(
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        )
        self.assertIn("No tuning curves", text)
        self.assertEqual(text, "No tuning curves")
        self.assertTrue(
            any(
                self.app.tuning_curve_canvas.type(item) == "window"
                for item in self.app.tuning_curve_canvas.find_all()
            )
        )
        self.assertEqual(
            self.app.tuning_attach_button.cget("text"),
            "Open…",
        )
        self.assertFalse(self.app.tuning_curve_status_label.winfo_ismapped())
        self.assertEqual(self.app.tuning_curve_status_label.cget("text"), "")

        with mock.patch.object(self.app, "_attach_tuning_curve") as attach:
            self.app._on_tuning_curve_click(SimpleNamespace(x=20, y=20))
        attach.assert_called_once_with()

        self.app._tuning_curve_error = "invalid tuning header"
        self.app._draw_tuning_curve()
        error_text = "\n".join(
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        )
        self.assertIn("Could not load tuning curves", error_text)
        self.assertIn("invalid tuning header", error_text)

    def test_loaded_tuning_curve_draws_line_and_polar_without_extending_units(self) -> None:
        tuning_path = Path(self.directory.name) / "tuning_curves.json"
        curve = tuple(float((index % 24) + 1) for index in range(constants_module.HD_RAW_BIN_COUNT))
        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path,
            {7: curve, 999: curve},
        )
        self.app.tuning_smoothing_var.set(False)
        self.app.tuning_plot_mode_var.set("Line")
        self.app._draw_tuning_curve()
        line_text = "\n".join(
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        )
        self.assertIn("Head direction (deg)", line_text)
        self.assertEqual(self.app.tuning_cluster_label.cget("text"), "Cluster 7")
        self.assertEqual(self.app.tuning_curve_status_label.cget("text"), "")
        self.assertFalse(self.app.tuning_curve_status_label.winfo_ismapped())

        self.app._sync_unit_combo()
        self.assertEqual(self.app._unit_combo_unit_ids, [7, 8])
        self.assertNotIn(999, self.app._unit_combo_unit_ids)

        self.app.tuning_plot_mode_var.set("Polar")
        self.app._draw_tuning_curve()
        polar_text = "\n".join(
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        )
        item_types = {
            self.app.tuning_curve_canvas.type(item)
            for item in self.app.tuning_curve_canvas.find_all()
        }
        self.assertIn("0°", polar_text)
        self.assertIn("90°", polar_text)
        self.assertNotIn("polygon", item_types)
        self.assertTrue(
            any(
                self.app.tuning_curve_canvas.type(item) == "line"
                and self.app.tuning_curve_canvas.itemcget(item, "fill") == "#1570ef"
                for item in self.app.tuning_curve_canvas.find_all()
            )
        )
        self.assertTrue(any(label.endswith(" Hz") for label in polar_text.splitlines()))
        self.assertFalse(
            any(
                self.app.tuning_curve_canvas.type(item) == "oval"
                and self.app.tuning_curve_canvas.itemcget(item, "dash")
                for item in self.app.tuning_curve_canvas.find_all()
            )
        )

        self.app.tuning_plot_mode_var.set("Auto")
        self.app.polar_layout_var.set(False)
        self.assertEqual(self.app._effective_tuning_plot_mode(), "Line")
        self.app.polar_layout_var.set(True)
        self.assertEqual(self.app._effective_tuning_plot_mode(), "Polar")

    def test_polar_shortcut_updates_auto_tuning_plot_immediately(self) -> None:
        self.app._select_tab(0)
        self.app.update()
        self.app.tuning_curve_data = companions_module.TuningCurveData(
            Path(self.directory.name) / "tuning_curves.json",
            {7: tuple(2.0 for _ in range(constants_module.HD_RAW_BIN_COUNT))},
        )
        self.app.tuning_plot_mode_var.set("Auto")
        self.app.tuning_smoothing_var.set(False)
        for mode in ("Polar", "Line"):
            self.app._toggle_polar_layout()
            text = "\n".join(
                self.app.tuning_curve_canvas.itemcget(item, "text")
                for item in self.app.tuning_curve_canvas.find_all()
                if self.app.tuning_curve_canvas.type(item) == "text"
            )
            self.assertIn("0°" if mode == "Polar" else "Head direction (deg)", text)
        self.app.tuning_plot_mode_var.set("Line")
        with mock.patch.object(self.app, "_draw_tuning_curve") as draw:
            self.app._toggle_polar_layout()
        draw.assert_not_called()

    def test_hd_class_label_tracks_selected_unit_and_hides_zero(self) -> None:
        tuning_path = Path(self.directory.name) / "tuning_curves.json"
        curve = tuple(float((index % 24) + 1) for index in range(constants_module.HD_RAW_BIN_COUNT))
        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path,
            {7: curve, 8: curve},
            hd_classes={7: 1, 8: 2},
        )
        self.app.tuning_smoothing_var.set(False)

        self.app._set_selected_unit_id(7)
        self.app._draw_tuning_curve()
        self.assertEqual(self.app.tuning_hd_class_label.cget("text"), "1")
        self.assertEqual(self.app.tuning_hd_class_label.cget("style"), "HDClass1.TLabel")

        self.app._set_selected_unit_id(8)
        self.app._draw_tuning_curve()
        self.assertEqual(self.app.tuning_hd_class_label.cget("text"), "2")
        self.assertEqual(self.app.tuning_hd_class_label.cget("style"), "HDClass2.TLabel")

        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path,
            {7: curve, 8: curve},
            hd_classes={7: 3, 8: 2},
        )
        self.app._set_selected_unit_id(7)
        self.app._draw_tuning_curve()
        self.assertEqual(self.app.tuning_hd_class_label.cget("text"), "3")
        self.assertEqual(self.app.tuning_hd_class_label.cget("style"), "HDClass3.TLabel")

        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path,
            {7: curve, 8: curve},
            hd_classes={7: 0, 8: None},
        )
        self.app._set_selected_unit_id(7)
        self.app._draw_tuning_curve()
        self.assertEqual(self.app.tuning_hd_class_label.cget("text"), "")

        self.app._set_selected_unit_id(8)
        self.app._draw_tuning_curve()
        self.assertEqual(self.app.tuning_hd_class_label.cget("text"), "")

        self.app.tuning_curve_data = None
        self.app._draw_tuning_curve()
        self.assertEqual(self.app.tuning_hd_class_label.cget("text"), "")

    def test_tuning_provenance_info_is_visible_and_reports_ttl_timebase(self) -> None:
        tuning_path = Path(self.directory.name) / "tuning_curves.json"
        curve = tuple(2.0 for _index in range(constants_module.HD_RAW_BIN_COUNT))
        metadata = companions_module.TuningCurveMetadata(
            timebase="Open Ephys ADC seconds",
            timestamp_reference="Exposure TTL rising edge",
            angle_convention_note="0° up; positive counterclockwise",
            feature_fs_hz=119.82,
            classification=companions_module.TuningCurveClassificationProvenance(
                method="Rayleigh and circular shuffle",
                rayleigh_alpha=0.05,
                shuffle_alpha=0.01,
                num_shuffle=1000,
            ),
            ttl_qc=companions_module.TuningCurveTTLProvenance(
                ttl_pulse_count=12_345,
                median_period_s=0.008346,
                measured_rate_hz=119.82,
                camera_input_channel=2,
                camera_ttl_threshold=1.5,
                camera_ttl_active_high=True,
                motive_frame_count_raw=451_971,
                matched_motive_frame_count=451_970,
                dropped_motive_frame_ids=(451_970,),
                frame_alignment_policy_requested="drop_unmatched_last_frame",
                frame_alignment_policy_applied="drop_unmatched_last_frame",
                frame_timestamp_mapping="one_gated_exposure_pulse_center_per_matched_motive_frame",
            ),
        )
        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path,
            {7: curve},
            metadata=metadata,
        )
        self.app.notebook.select(0)
        self.app._set_selected_unit_id(7)
        self.app._draw_tuning_curve()
        self.app.update()

        self.assertTrue(self.app.tuning_provenance_button.winfo_ismapped())
        with mock.patch.object(tk_support_module.messagebox, "showinfo") as show_info:
            self.app._show_tuning_provenance()
        show_info.assert_called_once()
        title, detail = show_info.call_args.args
        self.assertEqual(title, "Tuning Provenance")
        self.assertIn("Exposure TTL rising edge", detail)
        self.assertIn("0° up; positive counterclockwise", detail)
        self.assertIn("Motive trigger TTLs", detail)
        self.assertIn("12345", detail)
        self.assertIn("451970 / 451971", detail)
        self.assertIn("drop_unmatched_last_frame", detail)
        self.assertIn("451970", detail)

        self.app.tuning_curve_data = companions_module.TuningCurveData(tuning_path, {7: curve})
        self.app._draw_tuning_curve()
        self.app.update()
        self.assertTrue(self.app.tuning_provenance_button.winfo_ismapped())
        with mock.patch.object(tk_support_module.messagebox, "showinfo") as show_info:
            self.app._show_tuning_provenance()
        show_info.assert_called_once()
        _title, detail = show_info.call_args.args
        self.assertIn("Legacy", detail)
        self.assertIn("Timing / occupancy", detail)
        self.assertIn("Not recorded", detail)

        missing_curve = (float("nan"),) * 6 + curve[6:]
        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path, {7: missing_curve}
        )
        self.app.tuning_smoothing_var.set(False)
        self.app._draw_tuning_curve()
        with mock.patch.object(tk_support_module.messagebox, "showinfo") as show_info:
            self.app._show_tuning_provenance()
        _title, detail = show_info.call_args.args
        self.assertIn("Bins without occupancy", detail)

    def test_tuning_polar_uses_one_outline_and_an_explicit_hz_axis(self) -> None:
        rates = tuple(float(index + 1) for index in range(30))
        angles = tuple(index * 12.0 for index in range(30))

        self.app.tuning_curve_canvas.delete("all")
        draw_tuning_polar(self.app.tuning_curve_canvas, angles, rates, 7, max(rates))

        item_types = [
            self.app.tuning_curve_canvas.type(item)
            for item in self.app.tuning_curve_canvas.find_all()
        ]
        labels = {
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        }
        self.assertEqual(item_types.count("oval"), 1)
        self.assertIn("0 Hz", labels)
        self.assertIn(f"{max(rates):.3g} Hz", labels)

    def test_tuning_line_axis_starts_at_zero_and_ends_at_displayed_peak(self) -> None:
        self.app.tuning_curve_canvas.delete("all")
        draw_tuning_line(self.app.tuning_curve_canvas, (0.0, 180.0, 360.0), (8.0, 12.0, 10.0), 7)
        labels = [
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        ]
        self.assertIn("0", labels)
        self.assertIn("6", labels)
        self.assertIn("12", labels)
        self.assertNotIn("8", labels)
        zero_tick = next(
            item
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
            and self.app.tuning_curve_canvas.itemcget(item, "text") == "0"
        )
        left = 54.0
        right = max(self.app.tuning_curve_canvas.winfo_width(), 280) - 16.0
        self.assertAlmostEqual(
            self.app.tuning_curve_canvas.coords(zero_tick)[0],
            (left + right) / 2.0,
        )
        bottom = max(self.app.tuning_curve_canvas.winfo_height(), 220) - 44.0
        direction_labels = sorted(
            (
                self.app.tuning_curve_canvas.coords(item)[0],
                self.app.tuning_curve_canvas.itemcget(item, "text"),
            )
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
            and self.app.tuning_curve_canvas.coords(item)[1] == bottom + 16.0
        )
        self.assertEqual(
            [label for _x, label in direction_labels],
            ["180", "270", "0", "90", "180"],
        )

    def test_tuning_peaks_align_with_rf_angles_in_line_and_polar(self) -> None:
        canvas = self.app.tuning_curve_canvas
        width = max(canvas.winfo_width(), 280)
        height = max(canvas.winfo_height(), 220)
        angles = (0.0, 90.0, 180.0, 270.0)
        for angle, rf_angle, vector in (
            (0.0, 0.0, (0.0, -1.0)),
            (90.0, 90.0, (1.0, 0.0)),
            (270.0, -90.0, (-1.0, 0.0)),
        ):
            rates = tuple(float(value == angle) for value in angles)
            with self.subTest(angle=angle, mode="line"):
                canvas.delete("all")
                draw_tuning_line(self.app.tuning_curve_canvas, angles, rates, 7)
                curve = next(
                    item for item in canvas.find_all()
                    if canvas.type(item) == "line"
                    and canvas.itemcget(item, "fill") == "#1570ef"
                )
                coords = canvas.coords(curve)
                peak = min(zip(coords[::2], coords[1::2]), key=lambda point: point[1])
                expected_x = 54.0 + (width - 16.0 - 54.0) * (rf_angle + 180.0) / 360.0
                self.assertAlmostEqual(peak[0], expected_x)
                self.assertAlmostEqual(peak[1], 18.0)

            with self.subTest(angle=angle, mode="polar"):
                canvas.delete("all")
                draw_tuning_polar(self.app.tuning_curve_canvas, angles, rates, 7)
                curve = next(
                    item for item in canvas.find_all()
                    if canvas.type(item) == "line"
                    and canvas.itemcget(item, "fill") == "#1570ef"
                )
                coords = canvas.coords(curve)
                index = angles.index(angle) * 2
                radius = max(30.0, min(width, height) / 2.0 - 40.0)
                self.assertAlmostEqual(coords[index], width / 2.0 + radius * vector[0])
                self.assertAlmostEqual(coords[index + 1], height / 2.0 + 8.0 + radius * vector[1])

    def test_compare_scale_uses_one_processed_peak_for_line_and_polar(self) -> None:
        tuning_path = Path(self.directory.name) / "tuning_curves.json"
        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path,
            {
                7: (10.0,) * constants_module.HD_RAW_BIN_COUNT,
                8: (20.0,) * constants_module.HD_RAW_BIN_COUNT,
            },
        )
        self.app._set_selected_unit_id(7)
        self.app.tuning_smoothing_var.set(False)
        self.app.tuning_plot_mode_var.set("Line")

        self.app.tuning_compare_scale_var.set(False)
        self.app._draw_tuning_curve()
        per_cell_labels = {
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        }
        self.assertIn("10", per_cell_labels)
        self.assertNotIn("20", per_cell_labels)

        self.app.tuning_compare_scale_var.set(True)
        self.app._draw_tuning_curve()
        shared_labels = {
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        }
        self.assertIn("20", shared_labels)
        self.assertEqual(self.app.tuning_curve_status_label.cget("text"), "")
        self.assertFalse(self.app.tuning_curve_status_label.winfo_ismapped())

        self.app.tuning_plot_mode_var.set("Polar")
        self.app._draw_tuning_curve()
        polar_labels = {
            self.app.tuning_curve_canvas.itemcget(item, "text")
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "text"
        }
        self.assertIn("20 Hz", polar_labels)
        self.assertNotIn("polygon", {
            self.app.tuning_curve_canvas.type(item)
            for item in self.app.tuning_curve_canvas.find_all()
        })

    def test_one_and_two_bin_tuning_curves_remain_visible(self) -> None:
        tuning_path = Path(self.directory.name) / "tuning_curves.json"
        curve = tuple(float(index + 1) for index in range(constants_module.HD_RAW_BIN_COUNT))
        self.app.tuning_curve_data = companions_module.TuningCurveData(tuning_path, {7: curve})
        self.app.tuning_smoothing_var.set(False)

        self.app.tuning_display_bins_var.set(1)
        self.app.tuning_plot_mode_var.set("Line")
        self.app._draw_tuning_curve()
        line_markers = [
            item
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "oval"
            and self.app.tuning_curve_canvas.itemcget(item, "fill") == "#1570ef"
        ]
        self.assertEqual(len(line_markers), 1)

        self.app.tuning_display_bins_var.set(2)
        self.app.tuning_plot_mode_var.set("Polar")
        self.app._draw_tuning_curve()
        polar_markers = [
            item
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "oval"
            and self.app.tuning_curve_canvas.itemcget(item, "fill") == "#1570ef"
        ]
        self.assertEqual(len(polar_markers), 2)
        self.assertFalse(
            any(
                self.app.tuning_curve_canvas.type(item) == "line"
                and self.app.tuning_curve_canvas.itemcget(item, "fill") == "#1570ef"
                for item in self.app.tuning_curve_canvas.find_all()
            )
        )

        self.app.tuning_curve_data = companions_module.TuningCurveData(
            tuning_path,
            {7: (0.0,) * constants_module.HD_RAW_BIN_COUNT},
        )
        self.app.tuning_display_bins_var.set(30)
        self.app._draw_tuning_curve()
        zero_markers = [
            item
            for item in self.app.tuning_curve_canvas.find_all()
            if self.app.tuning_curve_canvas.type(item) == "oval"
            and self.app.tuning_curve_canvas.itemcget(item, "fill") == "#1570ef"
        ]
        self.assertEqual(len(zero_markers), 1)

    def test_settings_tabs_and_dependent_controls(self) -> None:
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings.destroy)
        self.assertEqual(
            [settings.notebook.tab(tab, "text") for tab in settings.notebook.tabs()],
            ["General", "RF Map", "Waveform", "Tuning Curve", "Sync", "Paths"],
        )

        settings.show_tuning_curve_var.set(False)
        settings.show_waveform_var.set(False)
        settings.show_probe_layout_var.set(False)
        settings.tuning_smoothing_var.set(False)
        settings.update_idletasks()
        self.assertIn("disabled", settings.auto_tuning_check.state())
        self.assertIn("disabled", settings.waveform_channel_mode_combo.state())
        self.assertIn("disabled", settings.auto_probe_check.state())
        self.assertIn("disabled", settings.tuning_sigma_entry.state())

        settings.show_tuning_curve_var.set(True)
        settings.show_waveform_var.set(True)
        settings.show_probe_layout_var.set(True)
        settings.tuning_smoothing_var.set(True)
        settings.update_idletasks()
        self.assertNotIn("disabled", settings.auto_tuning_check.state())
        self.assertNotIn("disabled", settings.waveform_channel_mode_combo.state())
        self.assertNotIn("disabled", settings.auto_probe_check.state())
        self.assertNotIn("disabled", settings.tuning_sigma_entry.state())

        pending = list(settings.winfo_children())
        button_labels = []
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk_support_module.ttk.Button):
                button_labels.append(widget.cget("text"))
        self.assertIn("Save", button_labels)
        self.assertIn("Cancel", button_labels)
        self.assertNotIn("Apply", button_labels)
        self.assertNotIn("Restore Defaults", button_labels)

    def test_applying_settings_updates_the_active_window(self) -> None:
        self.app._toggle_tuning_collapsed()
        self.app._app_root._rfm_active_viewer = self.app
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings.destroy)

        settings.rf_sum_start_var.set("4")
        settings.rf_sum_end_var.set("24")
        settings.rf_time_resolution_var.set("4")
        settings.rf_layout_var.set("Polar")
        settings.tuning_plot_mode_var.set("Line")
        settings.tuning_layout_var.set("Stacked")
        settings.tuning_display_bins_var.set("8")
        settings.tuning_smoothing_var.set(False)
        settings.tuning_smooth_sigma_var.set("24")
        settings.tuning_compare_scale_var.set(True)
        settings._commit(close=False)

        self.assertEqual(settings.error_var.get(), "")
        self.assertEqual(settings.tuning_display_bins_var.get(), "6")
        self.assertEqual(self.app.range_start_ms_var.get(), "4")
        self.assertEqual(self.app.range_end_ms_var.get(), "24")
        self.assertEqual(self.app.time_res_ms_var.get(), "4")
        self.assertTrue(self.app.polar_layout_var.get())
        self.assertEqual(self.app.tuning_plot_mode_var.get(), "Line")
        self.assertEqual(self.app.tuning_layout_var.get(), "Stacked")
        self.assertEqual(int(self.app.tuning_curve_pane.grid_info()["row"]), 1)
        self.assertEqual(int(self.app.tuning_curve_pane.grid_info()["column"]), 0)
        self.assertEqual(self.app.tuning_display_bins_var.get(), 6)
        self.assertFalse(self.app.tuning_smoothing_var.get())
        self.assertEqual(self.app.tuning_smooth_sigma_var.get(), 2.0)
        self.assertTrue(self.app.tuning_compare_scale_var.get())
        saved = json.loads(
            self.app._app_root._rfm_settings_path.read_text(encoding="utf-8")
        )
        self.assertEqual(saved["tuning_display_bins"], 6)
        self.assertEqual(saved["tuning_layout"], "Stacked")
        self.assertTrue(saved["tuning_compare_scale"])
        self.assertTrue(saved["rf_polar_layout"])

    @unittest.skipUnless(sys.platform == "darwin", "requires native macOS window rendering")
    def test_macos_settings_tabs_and_inspector_accept_their_status_colors(self) -> None:
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.addCleanup(settings._close)
        for tab in settings.notebook.tabs():
            settings.notebook.select(tab)
            settings.update_idletasks()
            self.assertTrue(settings.nametowidget(tab).winfo_ismapped())
            canvas = settings._tab_canvases[tab]
            self.assertGreaterEqual(canvas.bbox("all")[3], canvas.winfo_height())
        self.app._show_inspector()
        inspector = self.app.inspector_window
        inspector.update_idletasks()
        self.assertTrue(inspector.winfo_ismapped())
        self.assertGreaterEqual(inspector.result_cards_frame.winfo_height(), inspector._results_canvas.winfo_height())
        color = tk_support_module.ttk.Style(inspector).lookup("InspectorDetection.TLabel", "foreground")
        self.assertTrue(inspector.winfo_rgb(color))

    def test_aqua_document_commands_remain_available_with_sidebar_folded(self) -> None:
        if not self.app._mac_workspace:
            self.skipTest("Requires the native macOS document toolbar")
        install_window_sync(self.app)
        toolbar = self.app.unit_combo.master
        self.assertIs(toolbar.master, self.app)
        self.assertEqual(int(toolbar.grid_info()["columnspan"]), 2)
        for button, key in ((self.app.previous_unit_button, "previous"), (self.app.next_unit_button, "next"),
                            (self.app.probe_fold_button, "leading")):
            icon = self.app._pane_icons[key]
            self.assertGreater(icon.width(), 0)
            self.assertGreaterEqual(button.winfo_reqwidth(), icon.width())
            if key == "leading":
                self.assertGreater(icon.width(), icon.height())
            else:
                self.assertLess(icon.width(), icon.height())
            if "nsimage" in self.app.tk.call("image", "types"):
                self.assertEqual(self.app.tk.call("image", "type", str(icon)), "nsimage")
        for collapsed in (False, True):
            self.app.probe_collapsed_var.set(collapsed)
            self.app._sync_probe_collapsed_state()
            self.app.update_idletasks()
            for control in (
                self.app.probe_fold_button, self.app.unit_combo, self.app.addon_toolbar_buttons["window_sync"],
                self.app.open_toolbar_button, self.app.export_toolbar_button,
            ):
                self.assertTrue(control.winfo_ismapped(), control)
            self.assertEqual(bool(self.app.sidebar_panel.winfo_ismapped()), not collapsed)

    def test_probe_and_tuning_views_fold_and_restore(self) -> None:
        self.app.notebook.select(0)
        self.app._toggle_probe_collapsed()
        self.app._toggle_tuning_collapsed()
        self.app.update()
        initial_split_width = self.app.rf_split_container.winfo_width()

        self.app._toggle_probe_collapsed()
        self.app.update_idletasks()
        self.assertGreater(
            self.app.rf_split_container.winfo_width(), initial_split_width
        )
        expanded_rf_width = self.app.rf_map_pane.winfo_width()
        self.app._toggle_tuning_collapsed()
        self.app.update_idletasks()
        self.assertFalse(self.app.probe_canvas.winfo_ismapped())
        self.assertFalse(self.app.tuning_curve_canvas.winfo_ismapped())
        self.assertFalse(self.app.sidebar_panel.winfo_ismapped())
        self.assertTrue(self.app.sidebar_collapsed_rail.winfo_ismapped())
        self.assertTrue(self.app.tuning_curve_pane.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertTrue(self.app.tuning_collapsed_rail.winfo_ismapped())
        self.assertFalse(self.app.waveform_pane.winfo_ismapped())
        self.assertGreater(self.app.rf_map_pane.winfo_width(), expanded_rf_width)

        self.app._toggle_probe_collapsed()
        self.app._toggle_tuning_collapsed()
        self.app.update_idletasks()
        self.assertTrue(self.app.probe_canvas.winfo_ismapped())
        self.assertTrue(self.app.tuning_curve_canvas.winfo_ismapped())

    def test_rf_navigation_uses_cheap_best_cell_path(self) -> None:
        self.app.selected_cell = None
        with mock.patch.object(
            self.app.data,
            "metrics",
            side_effect=AssertionError("full metrics should remain lazy"),
        ):
            self.app._update_cell_label()
        self.assertIsNotNone(self.app.selected_cell)

    def test_probe_static_geometry_is_reused_across_unit_steps(self) -> None:
        base = Path(self.directory.name)
        self.app.probe_geometry = companions_module.ProbeGeometry(
            probe_name="ProbeA",
            positions_path=base / "positions.csv",
            channels_path=base / "channels.csv",
            units=(
                companions_module.ProbeUnitPosition(7, 0.0, 0.0),
                companions_module.ProbeUnitPosition(8, 10.0, 100.0),
            ),
            channels=(
                companions_module.ProbeChannel(0, 0.0, 0.0, 0),
                companions_module.ProbeChannel(1, 10.0, 100.0, 0),
            ),
        )
        self.app.probe_plot.invalidate()
        self.app._draw_probe_canvas()
        static_before = tuple(self.app.probe_canvas.find_withtag("probe-static"))

        self.app._set_selected_unit_id(8)
        self.app._draw_probe_canvas()
        static_after = tuple(self.app.probe_canvas.find_withtag("probe-static"))
        self.assertEqual(static_after, static_before)

        # RF-bin filtering changes the plotted population even with unchanged
        # geometry, dimensions and probe-region selection.
        for end_ms, expected_units in (("1", 0), ("30", 2)):
            self.app.range_end_ms_var.set(end_ms)
            self.app._on_range_changed()
            unit_dots = [
                item for item in self.app.probe_canvas.find_withtag("probe-static")
                if self.app.probe_canvas.type(item) == "oval"
            ]
            self.assertEqual(len(unit_dots), expected_units)

    def _prepare_probe_interaction(self) -> None:
        self.app.probe_geometry = companions_module.ProbeGeometry(
            probe_name="ProbeA",
            positions_path=Path(self.directory.name) / "positions.csv",
            channels_path=None,
            units=(
                companions_module.ProbeUnitPosition(7, 0.0, 0.0),
                companions_module.ProbeUnitPosition(8, 300.0, 300.0),
            ),
            channels=(
                companions_module.ProbeChannel(0, 0.0, 0.0, 0),
                companions_module.ProbeChannel(1, 300.0, 300.0, 0),
            ),
        )
        self.app._draw_probe_canvas()
        self.app.update()
        self.app._draw_probe_canvas()

    def test_probe_drag_shows_live_rectangle_until_region_is_applied(self) -> None:
        self._prepare_probe_interaction()
        canvas = self.app.probe_canvas
        start = self.app.probe_plot.projection.pixels(70.0, 70.0)
        end = self.app.probe_plot.projection.pixels(-5.0, -5.0)
        assert start is not None and end is not None
        start_x, start_y = (round(value) for value in start)
        end_x, end_y = (round(value) for value in end)
        start_probe = self.app.probe_plot.projection.microns(start_x, start_y)
        end_probe = self.app.probe_plot.projection.microns(end_x, end_y)
        assert start_probe is not None and end_probe is not None
        expected_region = companions_module.SpatialRegion.from_corners(
            *start_probe, *end_probe
        )

        canvas.event_generate("<ButtonPress-1>", x=start_x, y=start_y)
        canvas.event_generate("<B1-Motion>", x=end_x, y=end_y)
        self.app.update()

        self.assertIsNone(self.app.spatial_region)
        preview = canvas.find_withtag("probe-drag-preview")
        self.assertEqual(len(preview), 1)
        self.assertEqual(canvas.type(preview[0]), "rectangle")
        expected_coords = [
            min(start_x, end_x), min(start_y, end_y),
            max(start_x, end_x), max(start_y, end_y),
        ]
        self.assertEqual(canvas.coords(preview[0]), expected_coords)

        # A companion redraw while holding the mouse must keep the preview.
        self.app.probe_plot.invalidate()
        self.app._draw_probe_canvas()
        preview = canvas.find_withtag("probe-drag-preview")
        self.assertEqual(len(preview), 1)
        self.assertEqual(canvas.coords(preview[0]), expected_coords)

        canvas.event_generate("<ButtonRelease-1>", x=end_x, y=end_y)
        self.app.update()
        self.assertEqual(canvas.find_withtag("probe-drag-preview"), ())
        self.assertEqual(self.app.spatial_region, expected_region)
        self.assertEqual(self.app._unit_navigation_ids(), [7])

    def test_probe_drag_returning_near_start_stays_a_region_gesture(self) -> None:
        self._prepare_probe_interaction()
        canvas = self.app.probe_canvas
        point = self.app.probe_plot.projection.pixels(75.0, 75.0)
        assert point is not None
        x, y = (round(value) for value in point)

        canvas.event_generate("<ButtonPress-1>", x=x, y=y)
        canvas.event_generate("<B1-Motion>", x=x + 25, y=y - 25)
        canvas.event_generate("<B1-Motion>", x=x + 1, y=y + 1)
        canvas.event_generate("<ButtonRelease-1>", x=x + 1, y=y + 1)
        self.app.update()

        self.assertIsNotNone(self.app.spatial_region)
        self.assertEqual(self.app._unit_navigation_ids(), [])
        self.assertEqual(canvas.find_withtag("probe-drag-preview"), ())

    def test_probe_click_and_tiny_motion_select_nearest_unit_without_region(self) -> None:
        self._prepare_probe_interaction()
        canvas = self.app.probe_canvas
        # This is closest to unit 8 but well outside the old channel hit radius.
        point = self.app.probe_plot.projection.pixels(210.0, 210.0)
        assert point is not None
        x, y = (round(value) for value in point)

        for motion in (0, 1):
            with self.subTest(motion=motion):
                self.app._set_selected_unit_id(7)
                canvas.event_generate("<ButtonPress-1>", x=x, y=y)
                if motion:
                    canvas.event_generate("<B1-Motion>", x=x + motion, y=y)
                self.assertEqual(canvas.find_withtag("probe-drag-preview"), ())
                canvas.event_generate("<ButtonRelease-1>", x=x + motion, y=y)
                self.app.update()

                self.assertEqual(self.app._selected_unit_id_value(), 8)
                self.assertIsNone(self.app.spatial_region)
                self.assertEqual(self.app._unit_navigation_ids(), [7, 8])
                self.assertEqual(canvas.find_withtag("probe-drag-preview"), ())

    def test_probe_click_clears_existing_region_for_inside_and_outside_units(self) -> None:
        self._prepare_probe_interaction()
        canvas = self.app.probe_canvas
        for unit_id, coordinate in ((7, 0.0), (8, 300.0)):
            with self.subTest(unit_id=unit_id):
                self.app._apply_spatial_region(
                    companions_module.SpatialRegion.from_corners(-10, -10, 10, 10)
                )
                self.assertEqual(self.app._unit_navigation_ids(), [7])
                point = self.app.probe_plot.projection.pixels(coordinate, coordinate)
                assert point is not None
                x, y = (round(value) for value in point)
                canvas.event_generate("<ButtonPress-1>", x=x, y=y)
                canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
                self.app.update()

                self.assertEqual(self.app._selected_unit_id_value(), unit_id)
                self.assertIsNone(self.app.spatial_region)
                self.assertEqual(self.app._unit_navigation_ids(), [7, 8])

    def test_probe_click_ignores_units_hidden_by_rf_quality_filter(self) -> None:
        self._prepare_probe_interaction()
        canvas = self.app.probe_canvas
        self.app.settings = replace(
            self.app.settings,
            rf_filter_units_with_zero_bins=True,
            rf_zero_bin_threshold=1,
        )
        with mock.patch.object(
            self.app.data,
            "zero_spike_spatial_bin_count",
            side_effect=lambda index, _start, _end: index,
        ):
            self.app._draw_probe_canvas()
            self.assertEqual(self.app._local_quality_visible_unit_ids(), [7])
            point = self.app.probe_plot.projection.pixels(300.0, 300.0)
            assert point is not None
            x, y = (round(value) for value in point)
            canvas.event_generate("<ButtonPress-1>", x=x, y=y)
            canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
            self.app.update()

            self.assertEqual(self.app._selected_unit_id_value(), 7)
            self.assertIsNone(self.app.spatial_region)
            self.assertEqual(self.app._unit_navigation_ids(), [7])

    def test_nan_probe_selection_overlay_and_spatial_filter_parity(self) -> None:
        base = Path(self.directory.name)
        self.app.probe_geometry = companions_module.ProbeGeometry(
            probe_name="ProbeA",
            positions_path=base / "positions.csv",
            channels_path=base / "channels.csv",
            units=(
                companions_module.ProbeUnitPosition(7, 0.0, 0.0),
                companions_module.ProbeUnitPosition(8, None, None),
            ),
            channels=(companions_module.ProbeChannel(0, 0.0, 0.0, 0),),
        )
        self.app._set_selected_unit_id(8)
        self.app.probe_plot.invalidate()
        self.app._draw_probe_canvas()

        selection = self.app.probe_canvas.find_withtag("probe-selection")
        self.assertEqual(len(selection), 1)
        self.assertEqual(self.app.probe_canvas.type(selection[0]), "text")
        self.assertEqual(self.app.probe_canvas.itemcget(selection[0], "text"), "NaN")
        self.assertEqual(self.app._unit_navigation_ids(), [7, 8])

        self.app._apply_spatial_region(
            companions_module.SpatialRegion.from_corners(-10, -10, 10, 10)
        )
        self.assertEqual(self.app._unit_navigation_ids(), [7])
        self.assertEqual(self.app._selected_unit_id_value(), 7)

        self.app._clear_spatial_filter()
        self.assertEqual(self.app._unit_navigation_ids(), [7, 8])

        self.app._set_selected_unit_id(8)
        self.app._apply_spatial_region(
            companions_module.SpatialRegion.from_corners(100, 100, 110, 110)
        )
        self.assertEqual(self.app._unit_navigation_ids(), [])
        self.assertEqual(self.app.probe_canvas.find_withtag("probe-selection"), ())

        self.app._clear_spatial_filter()
        self.assertEqual(self.app._unit_navigation_ids(), [7, 8])
        self.assertEqual(self.app._selected_unit_id_value(), 8)
        selection = self.app.probe_canvas.find_withtag("probe-selection")
        self.assertEqual(len(selection), 1)
        self.assertEqual(self.app.probe_canvas.itemcget(selection[0], "text"), "NaN")

    def test_missing_only_probe_geometry_still_draws_nan_selection(self) -> None:
        base = Path(self.directory.name)
        self.app.probe_geometry = companions_module.ProbeGeometry(
            probe_name="ProbeA",
            positions_path=base / "positions.csv",
            channels_path=None,
            units=(companions_module.ProbeUnitPosition(8, None, None),),
            channels=(),
        )
        self.app._set_selected_unit_id(8)
        self.app.probe_plot.invalidate()

        self.app._draw_probe_canvas()

        selection = self.app.probe_canvas.find_withtag("probe-selection")
        self.assertEqual(len(selection), 1)
        self.assertEqual(self.app.probe_canvas.itemcget(selection[0], "text"), "NaN")
        self.assertIn("0/1 units positioned", self.app.spatial_status_label.cget("text"))

    def test_optional_discovery_starts_off_the_tk_thread(self) -> None:
        probe_finished = threading.Event()
        worker_names = []

        def slow_probe(_path: Path) -> None:
            worker_names.append(threading.current_thread().name)
            time.sleep(0.12)
            probe_finished.set()
            return None

        self.app._optional_autoload_generation += 1
        generation = self.app._optional_autoload_generation
        with (
            mock.patch.object(gui, "discover_probe_geometry_paths", side_effect=slow_probe),
            mock.patch.object(gui, "discover_tuning_curve_path", return_value=None),
        ):
            started = time.perf_counter()
            self.app._autoload_optional_resources_deferred(generation)
            elapsed = time.perf_counter() - started
            self.assertLess(elapsed, 0.05)
            self.assertTrue(probe_finished.wait(1.0))

        self.assertTrue(worker_names)
        self.assertNotEqual(worker_names[0], threading.current_thread().name)

    def test_settings_newly_enabled_autoload_is_scheduled_off_tk(self) -> None:
        hidden = replace(
            self.app.settings,
            show_probe_layout=False,
            auto_load_probe_layout=False,
            show_tuning_curve=False,
            auto_load_tuning_curve=False,
        )
        self.assertTrue(
            self.app._apply_viewer_settings(
                hidden,
                persist=False,
                broadcast=False,
            )
        )
        enabled = replace(
            hidden,
            show_probe_layout=True,
            auto_load_probe_layout=True,
            show_tuning_curve=True,
            auto_load_tuning_curve=True,
        )

        with (
            mock.patch.object(
                gui,
                "discover_probe_geometry_paths",
                side_effect=AssertionError("must not run on Tk"),
            ),
            mock.patch.object(
                gui,
                "discover_tuning_curve_path",
                side_effect=AssertionError("must not run on Tk"),
            ),
            mock.patch.object(self.app, "_schedule_optional_autoload") as schedule,
        ):
            self.assertTrue(
                self.app._apply_viewer_settings(
                    enabled,
                    persist=False,
                    broadcast=False,
                )
            )

        schedule.assert_called_once_with()

    def test_optional_worker_always_enqueues_a_terminal_result(self) -> None:
        self.app._optional_result_queue = gui.queue.SimpleQueue()
        snapshot = {
            "generation": 99,
            "data_path": self.app.data.path,
            "load_probe": True,
            "load_tuning": True,
            "cluster_id": 7,
            "tuning_bins": 30,
            "tuning_smoothing": True,
            "tuning_sigma": 1.5,
        }

        with mock.patch.object(
            gui,
            "discover_probe_geometry_paths",
            side_effect=RuntimeError("unexpected discovery failure"),
        ):
            self.app._optional_autoload_worker(snapshot)

        result = self.app._optional_result_queue.get_nowait()
        while result.get("loading") is not None:
            result = self.app._optional_result_queue.get_nowait()
        self.assertEqual(result["generation"], 99)
        self.assertIn("unexpected discovery failure", str(result["worker_error"]))

    def test_missing_companions_leave_optional_panes_folded(self) -> None:
        self.app.notebook.select(0)
        self.app.update()
        self.app.show_tuning_curve_var.set(True)
        self.app.show_waveform_var.set(True)
        generation = self.app._optional_autoload_generation
        self.app._optional_result_queue.put(
            {
                "generation": generation,
                "data_path": self.app.data.path,
                "probe_geometry": None,
                "tuning_path": None,
                "tuning_data": None,
                "tuning_error": None,
            }
        )

        self.app._poll_optional_results()
        self.app.update_idletasks()

        self.assertTrue(self.app.tuning_collapsed_var.get())
        self.assertTrue(self.app.tuning_curve_pane.winfo_ismapped())
        self.assertFalse(self.app.tuning_curve_section.winfo_ismapped())
        self.assertTrue(self.app.tuning_collapsed_rail.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.assertFalse(self.app.waveform_pane.winfo_ismapped())
        self.assertFalse(self.app.probe_section.winfo_ismapped())
        self.assertFalse(self.app.sidebar_panel.winfo_ismapped())
        self.assertTrue(self.app.sidebar_collapsed_rail.winfo_ismapped())
        self.assertTrue(self.app.show_probe_layout_var.get())
        self.assertTrue(self.app.show_waveform_var.get())
        self.assertTrue(self.app.show_tuning_curve_var.get())

    def test_missing_waveform_completion_keeps_sidebar_folded(self) -> None:
        key = (7, self.app.waveform_channel_mode_var.get())
        self.app._waveform_generation += 1
        self.app._waveform_loading_key = key
        self.app._waveform_result_queue.put(gui.WaveformLoadResult(
            self.app._waveform_generation, self.app.data.path, key, None,
            "No companion data/waveform/Probe*/manifest.json was found for this RF dataset.",
        ))
        self.app._poll_waveform_results()
        self.app.update_idletasks()

        self.assertTrue(self.app.probe_collapsed_var.get())
        self.assertFalse(self.app.waveform_host.winfo_ismapped())
        self.assertFalse(self.app.sidebar_panel.winfo_ismapped())

    def test_waveform_completion_opens_sidebar_without_empty_probe_pane(self) -> None:
        key = (7, self.app.waveform_channel_mode_var.get())
        payload = {
            "matrix": [[-1.0, 1.0]],
            "times_ms": [-0.1, 0.1],
            "channel_labels": ["ch 1"],
            "best_channel_row": 0,
            "amplitude_limit_uv": 1.0,
            "max_ptp_uv": 2.0,
        }
        self.app._waveform_generation += 1
        self.app._waveform_loading_key = key
        self.app._waveform_result_queue.put(gui.WaveformLoadResult(
            self.app._waveform_generation, self.app.data.path, key, payload, None,
        ))
        self.app._poll_waveform_results()
        self.app.update_idletasks()

        self.assertFalse(self.app.probe_collapsed_var.get())
        self.assertTrue(self.app.sidebar_panel.winfo_ismapped())
        self.assertTrue(self.app.waveform_host.winfo_ismapped())
        self.assertFalse(self.app.probe_section.winfo_ismapped())
        self.assertTrue(self.app.probe_fold_button.winfo_ismapped())

        self.app._toggle_probe_collapsed()
        self.app._draw_waveform()
        self.app.update_idletasks()
        self.assertFalse(self.app.sidebar_panel.winfo_ismapped())

    def test_manual_sidebar_restore_keeps_attach_and_hide_available(self) -> None:
        self.app._toggle_probe_collapsed()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            self.app.update()
            if (
                self.app._optional_redraw_after is None
                and self.app.probe_attach_button.winfo_ismapped()
            ):
                break
            time.sleep(0.004)
        canvas = self.app.probe_canvas
        button = self.app.probe_attach_button
        diagnostic = (
            f"canvas={(canvas.winfo_width(), canvas.winfo_height())} "
            f"static_bbox={canvas.bbox('probe-static')} button_geometry={button.winfo_geometry()} "
            f"button_state={button.state()}"
        )
        self.assertTrue(self.app.sidebar_panel.winfo_ismapped())
        self.assertTrue(self.app.probe_canvas.winfo_ismapped())
        self.assertTrue(button.winfo_ismapped(), diagnostic)
        attach_item = next(
            item for item in canvas.find_all()
            if canvas.type(item) == "window" and canvas.itemcget(item, "window") == str(button)
        )
        x0, y0, x1, y1 = canvas.bbox(attach_item)
        self.assertGreaterEqual(x0, 0, diagnostic)
        self.assertGreaterEqual(y0, 0, diagnostic)
        self.assertLessEqual(x1, canvas.winfo_width(), diagnostic)
        self.assertLessEqual(y1, canvas.winfo_height(), diagnostic)
        self.assertTrue(self.app.probe_fold_button.winfo_ismapped())
        self.assertFalse(self.app.waveform_host.winfo_ismapped())

        self.app._toggle_probe_collapsed()
        positions = Path(self.directory.name) / "positions.probe"
        positions.write_text(
            "unit_index,unit_id,x_um,y_um\n0,7,10,20\n1,8,20,40\n",
            encoding="utf-8",
        )
        self.assertTrue(self.app._load_probe_geometry_path(positions))
        self.app.update_idletasks()
        self.assertFalse(self.app.probe_collapsed_var.get())
        self.assertTrue(self.app.probe_canvas.winfo_ismapped())

    def test_malformed_waveform_keeps_existing_diagnostic_visible(self) -> None:
        self.app.waveform_payload = None
        self.app._waveform_error = "Waveform artifact could not be loaded: invalid manifest"
        self.app._waveform_error_key = (7, self.app.waveform_channel_mode_var.get())
        self.app._draw_waveform()
        self.app.update_idletasks()
        self.assertTrue(self.app.sidebar_panel.winfo_ismapped())
        self.assertTrue(self.app.waveform_host.winfo_ismapped())
        self.assertFalse(self.app.probe_section.winfo_ismapped())

    def test_settings_validation_selects_and_marks_the_owning_tab(self) -> None:
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings.destroy)
        settings.notebook.select(settings._tab_widget_by_name["General"])
        settings.rf_sum_start_var.set("10")
        settings.rf_sum_end_var.set("10")

        settings._commit(close=False)

        selected = settings._tab_name_by_widget[str(settings.notebook.select())]
        self.assertEqual(selected, "RF Map")
        self.assertIn("start before end", settings._tab_error_vars["RF Map"].get())
        self.assertEqual(
            settings.notebook.tab(settings._tab_widget_by_name["RF Map"], "text"),
            "RF Map •",
        )
        self.assertEqual(settings.error_var.get(), "")

        settings.rf_sum_start_var.set("0")
        settings.rf_sum_end_var.set("20")
        settings._commit(close=False)
        self.assertEqual(settings._tab_error_vars["RF Map"].get(), "")
        self.assertEqual(
            settings.notebook.tab(settings._tab_widget_by_name["RF Map"], "text"),
            "RF Map",
        )

    def test_disabled_invalid_tuning_sigma_keeps_last_valid_value(self) -> None:
        expected_sigma = self.app._app_root._rfm_settings.tuning_smooth_sigma
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings.destroy)
        settings.tuning_smoothing_var.set(False)
        settings.tuning_smooth_sigma_var.set("not-a-number")

        settings._commit(close=False)

        self.assertEqual(settings.error_var.get(), "")
        self.assertEqual(settings._tab_error_vars["Tuning Curve"].get(), "")
        self.assertEqual(
            float(settings.tuning_smooth_sigma_var.get()),
            expected_sigma * 360.0 / constants_module.DEFAULT_HD_DISPLAY_BINS,
        )
        self.assertFalse(self.app.tuning_smoothing_var.get())
        self.assertEqual(self.app.tuning_smooth_sigma_var.get(), expected_sigma)

        settings.tuning_smoothing_var.set(True)
        settings.tuning_smooth_sigma_var.set("still-not-a-number")
        settings._commit(close=False)
        selected = settings._tab_name_by_widget[str(settings.notebook.select())]
        self.assertEqual(selected, "Tuning Curve")
        self.assertIn(
            "must be a number",
            settings._tab_error_vars["Tuning Curve"].get(),
        )

    def test_settings_apply_preserves_viewer_tab_and_suppresses_trace_publish(self) -> None:
        self.app.notebook.select(2)
        palette = next(
            value for value in constants_module.PALETTES if value != self.app.palette_var.get()
        )
        polar_radius = next(
            value
            for value in constants_module.POLAR_RADIUS_MODES
            if value != self.app.polar_radius_var.get()
        )
        updated = replace(
            self.app.settings,
            rf_palette=palette,
            rf_polar_radius=polar_radius,
            default_viewer_tab="rf",
        )

        with mock.patch.object(
            self.app,
            "_publish_pairing_state_if_changed",
        ) as publish:
            applied = self.app._apply_viewer_settings(
                updated,
                persist=False,
                broadcast=False,
            )

        self.assertTrue(applied)
        self.assertEqual(self.app._active_tab_key(), "timeline")
        self.assertFalse(self.app._pair_apply_in_progress)
        publish.assert_not_called()

        def fail_during_redraw() -> None:
            self.assertTrue(self.app._pair_apply_in_progress)
            raise RuntimeError("redraw failed")

        with mock.patch.object(self.app, "_update_all", side_effect=fail_during_redraw):
            with self.assertRaisesRegex(RuntimeError, "redraw failed"):
                self.app._apply_viewer_settings(
                    updated,
                    persist=False,
                    broadcast=False,
                )
        self.assertFalse(self.app._pair_apply_in_progress)

    def test_settings_commit_renders_each_visible_optional_view_once(self) -> None:
        self.app.notebook.select(0)
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings.destroy)

        with (
            mock.patch.object(
                self.app,
                "_draw_probe_canvas",
                wraps=self.app._draw_probe_canvas,
            ) as draw_probe,
            mock.patch.object(
                self.app,
                "_draw_tuning_curve",
                wraps=self.app._draw_tuning_curve,
            ) as draw_tuning,
            mock.patch.object(
                self.app,
                "_draw_waveform",
                wraps=self.app._draw_waveform,
            ) as draw_waveform,
        ):
            settings._commit(close=False)

        self.assertEqual(draw_probe.call_count, 1)
        self.assertEqual(draw_tuning.call_count, 1)
        self.assertEqual(draw_waveform.call_count, 1)

    def test_applying_settings_propagates_only_to_paired_windows(self) -> None:
        paired = self.app._open_json_window(self.app.data.path)
        self.assertIsNotNone(paired)
        assert paired is not None
        self.addCleanup(paired.destroy)
        select_sync_partners(self.app, [paired])
        self.app._app_root._rfm_active_viewer = self.app
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings.destroy)

        settings.rf_flip_y_var.set(True)
        settings.rf_palette_var.set("Viridis")
        settings.tuning_plot_mode_var.set("Polar")
        settings.tuning_display_bins_var.set("12")
        settings.tuning_compare_scale_var.set(True)
        settings.show_tuning_curve_var.set(False)
        settings.show_waveform_var.set(False)
        settings._commit(close=False)

        self.assertEqual(settings.error_var.get(), "")
        for viewer in (self.app, paired):
            self.assertTrue(viewer.flip_y_var.get())
            self.assertEqual(viewer.palette_var.get(), "Viridis")
            self.assertEqual(viewer.tuning_plot_mode_var.get(), "Polar")
            self.assertEqual(viewer.tuning_display_bins_var.get(), 12)
            self.assertTrue(viewer.tuning_compare_scale_var.get())
            self.assertFalse(viewer.show_tuning_curve_var.get())
            self.assertFalse(viewer.show_waveform_var.get())
            self.assertEqual(viewer.tuning_curve_pane.winfo_manager(), "")
            self.assertEqual(viewer.tuning_curve_section.winfo_manager(), "")
            self.assertFalse(viewer.inspector_window.winfo_ismapped())

    def test_reused_settings_window_follows_the_active_viewer(self) -> None:
        second = self.app._open_json_window(self.app.data.path)
        self.assertIsNotNone(second)
        assert second is not None
        self.addCleanup(second.destroy)
        self.app._app_root._rfm_active_viewer = self.app
        self.app._show_settings()
        settings = self.app._app_root._rfm_settings_window
        self.assertIsInstance(settings, settings_window_module.SettingsWindow)
        self.addCleanup(settings.destroy)

        self.app._app_root._rfm_active_viewer = second
        second._show_settings()

        self.assertIs(settings.owner, second)
        self.assertEqual(settings.transient(), str(second.winfo_toplevel()))

    def test_optional_file_drop_returns_copy_only_after_successful_load(self) -> None:
        event = SimpleNamespace(data=str(Path(self.directory.name) / "tuning_curves.json"))
        with mock.patch.object(
            self.app,
            "_load_tuning_curve_path",
            return_value=True,
        ) as loader:
            result = self.app._on_optional_file_drop("tuning", event)
        self.assertEqual(result, self.app._dnd_copy_action)
        loader.assert_called_once()

        with mock.patch.object(
            self.app,
            "_load_tuning_curve_path",
            return_value=False,
        ):
            result = self.app._on_optional_file_drop("tuning", event)
        self.assertEqual(result, self.app._dnd_refuse_action)

        self.app.show_tuning_curve_var.set(False)
        with mock.patch.object(self.app, "_load_tuning_curve_path") as hidden_loader:
            result = self.app._on_optional_file_drop("tuning", event)
        self.assertEqual(result, self.app._dnd_refuse_action)
        hidden_loader.assert_not_called()
        self.assertEqual(
            self.app._on_optional_file_drop("unknown", event),
            self.app._dnd_refuse_action,
        )

    def test_missing_probe_click_opens_the_positions_picker(self) -> None:
        self.app.show_probe_layout_var.set(True)
        self.app.probe_geometry = None
        self.app._draw_probe_canvas()
        event = SimpleNamespace(x=40, y=40)

        with mock.patch.object(
            tk_support_module.filedialog,
            "askopenfilename",
            return_value="",
        ) as picker:
            self.app.probe_plot.press(event)
            self.app._on_probe_release(event)

        picker.assert_called_once()
        self.assertEqual(picker.call_args.kwargs["title"], "Attach probe positions")

    def test_timeline_draws_separate_red_and_blue_y_axes(self) -> None:
        self.app.selected_cell = (0, 0, 0, 0)
        self.app._draw_timeline()
        canvas = self.app.canvases["timeline"]
        layout = self.app._canvas_layouts["timeline"]
        chart_x = float(layout["chart_x"])
        chart_y = float(layout["chart_y"])
        chart_w = float(layout["chart_w"])
        chart_h = float(layout["chart_h"])

        def has_vertical_axis(x: float, fill: str) -> bool:
            expected = [x, chart_y, x, chart_y + chart_h]
            return any(
                canvas.type(item) == "line"
                and canvas.itemcget(item, "fill") == fill
                and canvas.coords(item) == expected
                for item in canvas.find_all()
            )

        self.assertTrue(has_vertical_axis(chart_x - 20, "#dc2626"))
        self.assertTrue(has_vertical_axis(chart_x + chart_w + 20, "#2563eb"))
        labels = [
            canvas.itemcget(item, "text")
            for item in canvas.find_all()
            if canvas.type(item) == "text"
        ]
        self.assertIn("Selected cell", labels)
        self.assertNotIn("Selected cell · same y", labels)

    def test_destroy_cancels_pending_resize_callback(self) -> None:
        self.app._schedule_redraw()
        self.assertIsNotNone(self.app._redraw_after)
        self.app.destroy()
        self.assertIsNone(self.app._redraw_after)
        self.app = None

    def test_discovered_json_menu_always_opens_a_new_window(self) -> None:
        labels = [
            self.app._discovered_json_menu.entrycget(index, "label")
            for index in range(self.app._discovered_json_menu.index("end") + 1)
        ]
        selected_index = next(index for index, label in enumerate(labels) if "viewer.json" in label)
        with mock.patch.object(self.app, "_open_json_window") as opener:
            self.app._discovered_json_menu.invoke(selected_index)
        opener.assert_called_once_with(self.app.data.path.resolve())

    def test_display_controls_are_main_area_and_collapsible(self) -> None:
        self.assertEqual(self.app.display_controls_frame.winfo_manager(), "")
        self.assertFalse(self.app.display_expanded_var.get())
        self.assertIs(self.app.range_start_spin.master, self.app.range_controls_frame)
        self.assertIs(self.app.range_end_spin.master, self.app.range_controls_frame)
        self.assertIs(self.app.reset_plot_range_button.master, self.app.range_controls_frame)
        self.assertIs(self.app.display_toggle_button.master, self.app.plot_controls_frame)
        self.assertGreater(
            int(self.app.reset_plot_range_button.grid_info()["column"]),
            int(self.app.range_end_spin.grid_info()["column"]),
        )
        self.assertEqual(int(self.app.display_toggle_button.grid_info()["column"]), 8)
        self.app._toggle_display_controls()
        self.app.update_idletasks()
        self.assertEqual(self.app.display_controls_frame.winfo_manager(), "grid")
        self.assertTrue(self.app.display_expanded_var.get())
        self.assertEqual(int(self.app.display_controls_frame.grid_info()["row"]), 1)
        self.assertIs(self.app.display_controls_frame.master.master, self.app.nametowidget(self.app.notebook.winfo_parent()))
        self.app._toggle_display_controls()
        self.assertEqual(self.app.display_controls_frame.winfo_manager(), "")

    def test_inspector_opens_from_view_menu_updates_and_closes_independently(self) -> None:
        self.app.notebook.select(0)
        self.app._update_all()
        self.app.update()
        inspector = self.app.inspector_window
        self.assertFalse(inspector.winfo_ismapped())
        self.assertFalse(self.app.cell_label.winfo_ismapped())
        self.assertFalse(self.app.unit_stats_label.winfo_ismapped())
        initial_rf_size = (self.app.canvases["rf"].winfo_width(), self.app.canvases["rf"].winfo_height())
        self.app._view_menu.invoke("Inspector…")
        # Deiconifying also queues native map events for the Notebook's children.
        self.app.update()
        self.assertTrue(inspector.winfo_ismapped())
        self.assertEqual(inspector.notebook.index("current"), 1)
        inspector.notebook.select(0)
        self.app.update()
        self.assertTrue(self.app.cell_label.winfo_ismapped())
        self.assertIn("bin", self.app.cell_label.cget("text"))
        self.assertTrue(self.app.unit_stats_label.winfo_ismapped())
        self.assertIn("cluster", self.app.unit_stats_label.cget("text"))
        self.assertIs(self.app.unit_stats_label.master, self.app.unit_info_pane)
        self.assertIs(self.app.cell_label.master, self.app.unit_info_pane)
        self.assertIs(self.app.cell_label.winfo_toplevel(), inspector)
        self.assertEqual((self.app.canvases["rf"].winfo_width(), self.app.canvases["rf"].winfo_height()), initial_rf_size)
        self.assertEqual(inspector.result_text.get("1.0", "end-1c"), self.app.results_pane.details.get())
        self.app.selected_cell = (0, 0, 0, 0)
        self.app._update_cell_label()
        self.assertIn("xIdx 1", self.app.unit_stats_label.cget("text"))
        previous_response = self.app.cell_label.cget("text")
        self.app._step_unit(1)
        self.assertIn("cluster 8", self.app.unit_stats_label.cget("text"))
        self.assertNotEqual(self.app.cell_label.cget("text"), previous_response)
        inspector.tk.call(inspector.protocol("WM_DELETE_WINDOW"))
        self.app.update()
        self.assertFalse(inspector.winfo_ismapped())
        self.assertTrue(self.app.winfo_ismapped())
        self.app._view_menu.invoke("Inspector…")
        self.app.update()
        self.assertIs(self.app.inspector_window, inspector)
        self.assertTrue(inspector.winfo_ismapped())
        inspector.focus_force()
        self.app.update()
        self.app._app_root._rfm_application.close_active_window()
        self.app.update()
        self.assertFalse(inspector.winfo_ismapped())
        self.assertTrue(self.app.winfo_ismapped())
        self.app._view_menu.invoke("Inspector…")
        inspector.focus_force()
        self.app.update()
        inspector.event_generate("<Command-w>" if sys.platform == "darwin" else "<Control-w>")
        self.app.update()
        self.assertFalse(inspector.winfo_ismapped())
        self.assertTrue(inspector.winfo_exists())

    def test_rf_and_saved_results_share_identical_viewport_height(self) -> None:
        self.app._toggle_tuning_collapsed()
        self.app.geometry("1120x720")
        canvas = self.app.canvases["rf"]
        self.app._select_tab_key("rf")
        self.app.update()
        rf_viewport = (canvas.winfo_rooty(), canvas.winfo_width(), canvas.winfo_height())
        rf_companion = (self.app.tuning_curve_pane.winfo_rooty(), self.app.tuning_curve_pane.winfo_height())
        self.app._select_tab_key("results")
        self.app.update()
        self.assertEqual(self.app.rf_split_container.grid_info()["in"], self.app.results_pane)
        self.assertEqual((canvas.winfo_rooty(), canvas.winfo_width(), canvas.winfo_height()), rf_viewport)
        self.assertEqual((self.app.tuning_curve_pane.winfo_rooty(), self.app.tuning_curve_pane.winfo_height()), rf_companion)
        self.assertTrue(self.app.results_pane.controls.winfo_ismapped())
        self.assertFalse(self.app.inspector_window.winfo_ismapped())
        self.app._select_tab_key("rf")
        self.app.update()
        self.assertEqual(self.app.rf_split_container.grid_info()["in"], self.app.rf_tab_frame)
        self.assertEqual((canvas.winfo_rooty(), canvas.winfo_width(), canvas.winfo_height()), rf_viewport)
        self.assertFalse(self.app.results_pane.controls.winfo_ismapped())

    def test_spatial_region_filters_navigation_and_handles_no_matches(self) -> None:
        positions_path = Path(self.directory.name) / "positions.csv"
        self.app.probe_geometry = companions_module.ProbeGeometry(
            probe_name="ProbeA",
            positions_path=positions_path,
            channels_path=None,
            units=(
                companions_module.ProbeUnitPosition(7, 0.0, 0.0),
                companions_module.ProbeUnitPosition(8, 300.0, 300.0),
            ),
            channels=(),
        )
        self.app._set_selected_unit_id(8)

        self.app._apply_spatial_region(companions_module.SpatialRegion.from_corners(-10, -10, 10, 10))
        self.assertEqual(self.app._unit_combo_unit_ids, [7])
        self.assertEqual(self.app._selected_unit_id_value(), 7)

        self.app._apply_spatial_region(companions_module.SpatialRegion.from_corners(100, 100, 110, 110))
        self.assertEqual(self.app._unit_combo_unit_ids, [])
        self.assertEqual(self.app.unit_idx.get(), -1)
        self.assertIn("No units match", self.app.status_label.cget("text"))

        self.app._handle_escape()
        self.assertIsNone(self.app.spatial_region)
        self.assertEqual(self.app._unit_combo_unit_ids, [7, 8])

    def test_paired_unit_outside_local_region_clears_spatial_filter(self) -> None:
        self.app.probe_geometry = companions_module.ProbeGeometry(
            probe_name="ProbeA",
            positions_path=Path(self.directory.name) / "positions.csv",
            channels_path=None,
            units=(
                companions_module.ProbeUnitPosition(7, 0.0, 0.0),
                companions_module.ProbeUnitPosition(8, 300.0, 300.0),
            ),
            channels=(),
        )
        self.app._apply_spatial_region(companions_module.SpatialRegion.from_corners(-10, -10, 10, 10))
        self.assertEqual(self.app._unit_combo_unit_ids, [7])

        incoming = replace(self.app._capture_pairing_state(), unit_id=8)
        self.app._apply_pairing_state(incoming, frozenset({"unit"}))

        self.assertIsNone(self.app.spatial_region)
        self.assertEqual(self.app._selected_unit_id_value(), 8)
        self.assertEqual(self.app._unit_combo_unit_ids, [7, 8])


if __name__ == "__main__":
    unittest.main()
