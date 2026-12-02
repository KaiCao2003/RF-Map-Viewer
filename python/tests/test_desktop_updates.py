import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from rfmapping_viewer.settings import ViewerSettings, load_viewer_settings, save_viewer_settings
from rfmapping_viewer.tk_support import tk, ttk
from rfmapping_viewer.updates import DesktopUpdates


class DesktopUpdateTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(self.root.destroy)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root._rfm_settings_path = Path(directory.name) / "settings.json"
        self.root._rfm_settings = load_viewer_settings(self.root._rfm_settings_path)
        with mock.patch("rfmapping_viewer.updates.packaged_updater", return_value=(Path("helper"), Path("app"))):
            self.updates = DesktopUpdates(self.root, mock.Mock(), mock.Mock())
        self.start = self.enterContext(mock.patch.object(self.updates, "_start"))
        self.start.return_value.poll.return_value = 0
        self.start.return_value.returncode = 0
        self.start.return_value.communicate.return_value = ("1.12.0\n", None)

    def wait_for(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.assertTrue(condition())

    def press(self, text):
        dialog = self.updates.dialog
        if hasattr(dialog, "buttons"):
            control = next(button for button in dialog.buttons.values() if button.title() == text)
            dialog.update_idletasks()
            control.performClick_(None)
            self.wait_for(lambda: not dialog.events.pending)
            return
        def walk(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button) and child.cget("text") == text:
                    return child
                if found := walk(child):
                    return found
        walk(dialog).invoke()

    def test_automatic_offer_installs_on_normal_quit_and_can_skip(self):
        self.assertTrue(self.updates.enabled.get())
        self.root.update_idletasks()
        self.start.assert_called_once_with("check", capture=True)
        self.wait_for(lambda: self.updates.worker is None)
        self.updates.install_on_exit(False)
        self.start.assert_called_with("install", "1.12.0", str(os.getpid()), "quit")
        self.press("Skip This Version")
        self.start.assert_called_with("skip", "1.12.0", capture=True)
        self.updates.install_on_exit(False)
        self.start.assert_called_with("skip", "1.12.0", capture=True)

    def test_another_instance_can_disable_an_automatic_install(self):
        self.root.update_idletasks()
        self.wait_for(lambda: self.updates.worker is None)
        save_viewer_settings(ViewerSettings(auto_update=False), self.root._rfm_settings_path)
        self.updates.install_on_exit(False)
        self.start.assert_called_once_with("check", capture=True)

    def test_disable_during_check_persists_and_manual_update_still_works(self):
        self.root.update_idletasks()
        self.updates.enabled.set(False)
        self.updates.toggle()
        self.wait_for(lambda: self.updates.worker is None)
        self.assertIsNone(self.updates.dialog)
        self.assertFalse(load_viewer_settings(self.root._rfm_settings_path).auto_update)
        self.updates.check()
        self.start.assert_called_once_with("check", capture=True)
        self.updates.check(manual=True)
        self.start.assert_called_with("manual", capture=True)
        self.wait_for(lambda: self.updates.worker is None)
        self.updates.install_on_exit(False)
        self.start.assert_called_with("manual", capture=True)
        self.press("Update Now")
        self.updates.restart.assert_called_once()
        self.updates.install_on_exit(True)
        self.start.assert_called_with("install", "1.12.0", str(os.getpid()), "restart")

    def test_disabling_after_download_disarms_install(self):
        self.root.update_idletasks()
        self.wait_for(lambda: self.updates.worker is None)
        self.press("Update on Quit")
        self.updates.enabled.set(False)
        self.updates.toggle()
        self.updates.install_on_exit(False)
        self.start.assert_called_once_with("check", capture=True)

    def test_old_settings_default_to_automatic_updates(self):
        self.assertTrue(ViewerSettings.from_mapping({"schema_version": 1}).auto_update)

    def test_close_preserves_same_version_choice_and_new_version_is_independent(self):
        self.root.update_idletasks()
        self.wait_for(lambda: self.updates.worker is None)
        self.press("Update on Quit")
        self.updates._offer("1.12.0", automatic=False)
        self.updates._dismiss()
        self.assertEqual(self.updates.install_choice, "on_quit")
        self.assertEqual(self.updates.pending, "1.12.0")
        self.updates._offer("1.13.0", automatic=False)
        self.updates.dialog.destroy()
        self.assertIsNone(self.updates.dialog)
        self.assertIsNone(self.updates.install_choice)
        self.assertEqual(self.updates.pending, "1.13.0")

    def test_tk_return_and_escape(self):
        if self.root.tk.call("tk", "windowingsystem") == "aqua":
            self.skipTest("native macOS keyboard routing is tested with Cocoa events")
        self.updates.enabled.set(False)
        self.updates._offer("1.12.0", automatic=False)
        dialog = self.updates.dialog
        self.root.update()
        dialog.focus_force()
        dialog.event_generate("<Return>")
        self.updates.restart.assert_called_once()
        dialog.event_generate("<Escape>")
        self.assertIsNone(self.updates.dialog)
        self.assertIsNone(self.updates.install_choice)
