"""Native software update actions on the real Cocoa window and key event loop."""

import sys
import time
import unittest

from gui_test_support import tk_test_root


@unittest.skipUnless(sys.platform == "darwin", "requires macOS AppKit")
class MacUpdatePanelTests(unittest.TestCase):
    def setUp(self):
        import AppKit as A
        from rfmapping_viewer.macos_updates import MacUpdatePanel

        root = tk_test_root()
        self.calls = []
        self.panel = MacUpdatePanel(root, "1.12.0", True,
                                    lambda: self.calls.append("now"), lambda: self.calls.append("quit"),
                                    lambda: self.calls.append("skip"), lambda: self.calls.append("close"))
        self.addCleanup(self.panel.destroy)
        A.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.panel.native_window.makeKeyAndOrderFront_(None)
        self.panel.update()
        self.panel.native_window.contentView().layoutSubtreeIfNeeded()

    def wait_for(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.panel.update()
            time.sleep(.01)
        self.assertTrue(condition(), f"First responder {self.panel.native_window.firstResponder()}, actions {self.calls}")

    def test_native_hierarchy_hit_targets_and_accessibility(self):
        import AppKit as A

        panel = self.panel
        window = panel.native_window
        self.assertIsNotNone(panel.icon.image())
        self.assertEqual(window.defaultButtonCell(), panel.buttons["now"].cell())
        self.assertEqual(panel.buttons["now"].keyEquivalent(), "\r")
        self.assertFalse(panel.buttons["skip"].isBordered())
        self.assertTrue(panel.buttons["quit"].isBordered())
        self.assertLess(A.NSMaxX(panel.buttons["skip"].frame()), A.NSMinX(panel.buttons["quit"].frame()))
        self.assertLess(A.NSMaxX(panel.buttons["quit"].frame()), A.NSMinX(panel.buttons["now"].frame()))
        self.assertGreater(A.NSMinY(panel.detail.frame()), A.NSMaxY(panel.buttons["now"].frame()))
        for key, label in {"skip": "Skip This Version", "quit": "Update on Quit", "now": "Update Now"}.items():
            button = panel.buttons[key]
            self.assertEqual(button.accessibilityLabel(), label)
            self.assertEqual(button.accessibilityIdentifier(), f"software-update-{key}")
            self.assertGreaterEqual(button.frame().size.height, 22)
            point = (A.NSMidX(button.bounds()), A.NSMidY(button.bounds()))
            host = window.contentView()
            hit = host.hitTest_(button.convertPoint_toView_(point, host.superview()))
            self.assertTrue(hit == button or hit.isDescendantOf_(button))
            button.accessibilityPerformPress()
            self.wait_for(lambda: self.calls and self.calls[-1] == key)

    def test_native_return_escape_and_keyboard_traversal(self):
        from macos_key_events import send_key

        panel = self.panel
        window = panel.native_window
        self.assertTrue(window.makeFirstResponder_(panel.buttons["now"]))
        send_key("\r", 36)
        self.wait_for(lambda: self.calls == ["now"])
        send_key("\t", 48)
        self.wait_for(lambda: window.firstResponder() == panel.buttons["skip"])
        send_key(" ", 49)
        self.wait_for(lambda: self.calls == ["now", "skip"])
        send_key("\t", 48)
        self.wait_for(lambda: window.firstResponder() == panel.buttons["quit"])
        send_key(" ", 49)
        self.wait_for(lambda: self.calls == ["now", "skip", "quit"])
        send_key("\x1b", 53)
        self.wait_for(lambda: self.calls == ["now", "skip", "quit", "close"])

    def test_cocoa_timer_press_returns_before_tk_action_and_next_timer(self):
        from Foundation import NSRunLoop, NSRunLoopCommonModes, NSTimer

        panel = self.panel
        events = []

        def completed():
            events.append("next Tk timer")
            panel.quit()

        def update_now():
            events.append("update action")
            panel.title("Update action delivered")
            panel.after(1, completed)

        def cocoa_timer(_timer):
            events.append("AppKit entered")
            panel.buttons["now"].accessibilityPerformPress()
            events.append("AppKit returned")

        panel.callbacks["now"] = update_now
        timer = NSTimer.timerWithTimeInterval_repeats_block_(0.1, False, cocoa_timer)
        NSRunLoop.currentRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)
        timeout = panel.after(4000, panel.quit)
        try:
            panel.mainloop()
        finally:
            timer.invalidate()
            panel.after_cancel(timeout)
        self.assertEqual(events, ["AppKit entered", "AppKit returned", "update action", "next Tk timer"])
        self.assertEqual(panel.title(), "Update action delivered")
