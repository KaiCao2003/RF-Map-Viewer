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
        self.owner.geometry("580x270")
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

    def wait_for(self, result):
        deadline = time.monotonic() + 3
        while not result() and time.monotonic() < deadline:
            self.owner.update()
            time.sleep(0.01)
        self.assertTrue(result())

    def test_cocoa_refresh_can_schedule_followup_work_on_tk_mainloop(self):
        # Deliver the click from AppKit while Tcl_DoOneEvent owns the main thread.
        # A direct Python performClick call from a test does not exercise this boundary.
        complete = []
        self.view.refresh = lambda: self.owner.after(5, lambda: (complete.append(True), self.owner.quit()))
        timeout = self.owner.after(3000, self.owner.quit)
        self.view.refresh_button.performSelector_withObject_afterDelay_("performClick:", None, 0.05)
        try:
            self.owner.mainloop()
        finally:
            self.owner.after_cancel(timeout)
        self.assertEqual(complete, [True])

    def test_each_catalog_get_button_can_be_scrolled_into_view_and_clicked(self):
        import AppKit as A
        import json
        from addon_test_support import ROOT, release_package

        catalog = json.loads((ROOT / "addons/catalog.json").read_text())
        items = {key: release_package(key)[0] for key in catalog}
        view = self.view
        view.update(items, {}, False, "")
        self.owner.update()
        host = view.window.contentView()
        clip = view.scroll.contentView()
        for key in items:
            with self.subTest(key=key):
                row = view.rows[key]
                row.scrollRectToVisible_(row.bounds())
                self.owner.update_idletasks()
                row_rect = row.convertRect_toView_(row.bounds(), clip)
                self.assertGreaterEqual(row_rect.origin.y, clip.bounds().origin.y - 1)
                self.assertLessEqual(A.NSMaxY(row_rect), A.NSMaxY(clip.bounds()) + 1)
                button = view.buttons[key, "get"]
                point = (A.NSMidX(button.bounds()), A.NSMidY(button.bounds()))
                hit = host.hitTest_(button.convertPoint_toView_(point, host.superview()))
                self.assertTrue(hit == button or (hit is not None and hit.isDescendantOf_(button)),
                                f"{key} button center hit {hit}")
                button.performClick_(None)
                self.wait_for(lambda: self.install.call_args is not None and self.install.call_args.args == (key,))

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
        self.assertGreater(get.convertRect_toView_(get.bounds(), view.rows["roi"]).origin.x, 300)
        get.performClick_(None)
        self.wait_for(lambda: self.install.called)
        self.install.assert_called_once_with("roi")
        view.refresh_button.performClick_(None)
        self.wait_for(lambda: self.refresh.called)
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
        self.wait_for(lambda: self.install.call_count == 2)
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
        self.wait_for(lambda: self.remove.called)
        self.remove.assert_called_once_with("roi")

    def test_sources_toolbar_dispatches_selected_catalog_and_management_actions(self):
        import AppKit as A

        url = "https://lab.example/addons.json"
        self.owner.source = url
        self.owner.sources = (url,)
        self.owner.source_choices = lambda: [("", "Official catalog"), (url, url)]
        self.owner.select_source = Mock()
        self.owner.open_developer_guide = Mock()
        self.owner.add_source = Mock()
        self.owner.remove_source = Mock()
        view = self.view
        self.owner.update()
        self.assertEqual(view.sources_button.window(), view.window)
        menu = view.sources_menu()
        self.assertEqual(menu.itemWithTitle_(url).state(), A.NSControlStateValueOn)
        for label, callback, args in (("Official catalog", self.owner.select_source, ("",)),
                                      ("Add Source…", self.owner.add_source, ()),
                                      ("Add-on Developer Guide", self.owner.open_developer_guide, ()),
                                      ("Remove This Source", self.owner.remove_source, ())):
            menu.performActionForItemAtIndex_(menu.indexOfItemWithTitle_(label))
            self.wait_for(lambda: callback.called)
            callback.assert_called_once_with(*args)
        view.update({}, {}, True, "Checking source")
        self.assertTrue(view.sources_button.isEnabled())
        view.update({}, {}, True, "Installing", installing=True)
        self.assertFalse(view.sources_button.isEnabled())

    def test_empty_and_keyboard_close(self):
        self.view.update({}, {}, False, "Catalog unavailable while offline.")
        self.owner.update()
        self.assertFalse(self.view.empty.isHidden())
        self.assertEqual(self.view.empty.stringValue(), "Catalog unavailable while offline.")
        self.assertTrue(self.view.group.isHidden())
        self.view.content.cancelOperation_(None)
        self.wait_for(lambda: self.owner.request_close.called)
        self.owner.request_close.assert_called_once_with()
