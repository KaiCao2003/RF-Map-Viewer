"""Exercise the actual AppKit controls mounted on Tk's macOS Add-ons window."""

import sys
import time
import unittest
from unittest.mock import Mock

from gui_test_support import tk_test_root
from rfmapping_viewer.addons import Addon
from rfmapping_viewer.tk_support import tk


@unittest.skipUnless(sys.platform == "darwin", "requires native AppKit")
class MacOSAddonsTests(unittest.TestCase):
    def setUp(self):
        from rfmapping_viewer.macos_addons import NativeAddonsView

        self.owner = tk.Toplevel(tk_test_root())
        self.owner.geometry("580x264")
        self.owner.request_close = Mock()
        self.owner.update()
        self.addCleanup(self.owner.destroy)
        self.refresh, self.install, self.remove = Mock(), Mock(), Mock()
        self.view = NativeAddonsView(self.owner, self.refresh, self.install, self.remove)
        self.addCleanup(self.view.detach)
        self.roi = Addon("roi", "Annotate ROI", "Label units by region.", "1.0.2", "roi-1.0.2.zip", "0" * 64)
        self.old_roi = Addon("roi", self.roi.name, self.roi.description, "1.0.0", "roi-1.0.0.zip", "0" * 64)
        self.ccg = Addon("ccg", "Cross-correlogram", "Compare spike timing.", "1.0.1", "ccg-1.0.1.zip", "0" * 64)
        self.items = {"roi": self.roi, "ccg": self.ccg}

    def test_native_controls_dispatch_preserve_identity_and_adapt_to_receipts(self):
        view = self.view
        view.update(self.items, {}, False, "")
        self.owner.update()
        self.assertEqual(view.content.window(), view.window)
        self.assertEqual(view.window.toolbar(), view.toolbar)
        self.assertGreater(view.content.bounds().size.width, 400)
        self.assertGreater(view.content.bounds().size.height, 140)
        self.assertEqual(set(view.rows), set(self.items))
        self.assertTrue(view.empty.isHidden())
        self.assertFalse(view.group.isHidden())
        get = view.buttons["roi", "get"]
        self.assertEqual(get.accessibilityIdentifier(), "addon-roi-get")
        self.assertEqual(get.accessibilityLabel(), "Get Annotate ROI")
        self.assertEqual(get.window(), view.window)
        self.assertGreater(get.frame().origin.x, 300)
        get.performClick_(None)
        self.install.assert_called_once_with("roi")
        view.refresh_button.performClick_(None)
        self.refresh.assert_called_once_with()

        view.update(self.items, {}, True, "Checking for updates…")
        self.assertEqual(view.buttons["roi", "get"], get)
        self.assertFalse(get.isEnabled())
        self.assertTrue(view.refresh_button.isHidden())
        self.assertEqual(view.window.subtitle(), "Checking for updates…")

        view.update(self.items, {"roi": self.old_roi}, False, "")
        update = view.buttons["roi", "update"]
        self.assertEqual(update.accessibilityLabel(), "Update Annotate ROI")
        update.performClick_(None)
        self.assertEqual(self.install.call_args.args, ("roi",))
        self.assertTrue(view.window.makeFirstResponder_(update))
        view.update(self.items, {"roi": self.roi}, False, "")
        self.assertNotIn(("roi", "update"), view.buttons)
        info = view.buttons["roi", "info"]
        self.assertEqual(view.window.firstResponder(), info)
        self.assertEqual(info.accessibilityLabel(), "More options for Annotate ROI")

    def test_remove_sheet_can_cancel_and_confirm_without_blocking_tk(self):
        import AppKit as A

        view = self.view
        view.update(self.items, {"roi": self.roi}, False, "")
        for response in (A.NSAlertFirstButtonReturn, A.NSAlertSecondButtonReturn):
            view.confirm_removal("roi")
            self.owner.update()
            self.assertEqual(view.window.attachedSheet(), view.alert.window())
            view.window.endSheet_returnCode_(view.alert.window(), response)
            deadline = time.monotonic() + 5
            while view.alert is not None and time.monotonic() < deadline:
                self.owner.update()
                time.sleep(0.01)
            self.assertIsNone(view.alert)
            if response == A.NSAlertFirstButtonReturn:
                self.remove.assert_not_called()
        self.remove.assert_called_once_with("roi")

    def test_empty_and_keyboard_close(self):
        self.view.update({}, {}, False, "Catalog unavailable while offline.")
        self.owner.update()
        self.assertFalse(self.view.empty.isHidden())
        self.assertEqual(self.view.empty.stringValue(), "Catalog unavailable while offline.")
        self.assertTrue(self.view.group.isHidden())
        self.view.content.cancelOperation_(None)
        self.owner.request_close.assert_called_once_with()
