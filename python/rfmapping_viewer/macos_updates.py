"""Native update offer and informational alerts on macOS."""

from __future__ import annotations

import weakref

import AppKit as A
import objc
from Foundation import NSObject
from objc import super

from rfmapping_viewer.app_icon import app_icon_path
from rfmapping_viewer.constants import APP_DISPLAY_VERSION
from rfmapping_viewer.native_actions import TkActionQueue
from rfmapping_viewer.tk_support import macos_window, tk


def _app_image():
    return A.NSImage.alloc().initWithContentsOfFile_(str(app_icon_path()))


class RFUpdateActions(NSObject):
    @objc.IBAction
    def choose_(self, sender):
        panel = self.panel()
        panel.events.submit(panel.callbacks[str(sender.identifier())])


class RFUpdateContentView(A.NSView):
    def drawRect_(self, rect):
        A.NSColor.windowBackgroundColor().setFill()
        A.NSRectFill(rect)

    def cancelOperation_(self, sender):
        panel = self.panel()
        panel.events.submit(panel.close_offer)

    def performKeyEquivalent_(self, event):
        flags = event.modifierFlags()
        other = A.NSEventModifierFlagOption | A.NSEventModifierFlagShift | A.NSEventModifierFlagControl
        if event.keyCode() == 53 or (flags & A.NSEventModifierFlagCommand and not flags & other
                                    and event.charactersIgnoringModifiers() == "w"):
            self.cancelOperation_(self)
            return True
        if event.keyCode() == 48 and not flags & (A.NSEventModifierFlagCommand | A.NSEventModifierFlagControl
                                                   | A.NSEventModifierFlagOption):
            panel = self.panel()
            panel.events.submit(panel.cycle_focus, -1 if flags & A.NSEventModifierFlagShift else 1)
            return True
        return super().performKeyEquivalent_(event)


class MacUpdatePanel(tk.Toplevel):
    """Tk owns the window lifecycle. AppKit owns its content and actionable controls."""

    def __init__(self, root, version, scheduled, update_now, on_quit, skip, close):
        super().__init__(root)
        self.title("Software Update")
        height = 158 if scheduled else 145
        self.geometry(f"480x{height}")
        self.minsize(480, height)
        self.resizable(False, False)
        self.close_offer = close
        self.protocol("WM_DELETE_WINDOW", close)
        self.callbacks = {"now": update_now, "quit": on_quit, "skip": skip}
        self.events = TkActionQueue(self)
        self.actions = RFUpdateActions.alloc().init()
        self.actions.panel = weakref.ref(self)
        self.buttons = {}

        # Realize Tk's requested size before attaching AppKit content. An
        # otherwise empty fixed-size Toplevel can initially be just one point high.
        self.update_idletasks()
        self.native_window = macos_window(self)
        host = self.native_window.contentView()
        self.content = RFUpdateContentView.alloc().initWithFrame_(host.bounds())
        self.content.panel = weakref.ref(self)
        host.addSubview_positioned_relativeTo_(self.content, A.NSWindowAbove, None)
        self.content.setTranslatesAutoresizingMaskIntoConstraints_(False)
        guide = self.native_window.contentLayoutGuide()
        A.NSLayoutConstraint.activateConstraints_([
            self.content.leadingAnchor().constraintEqualToAnchor_(guide.leadingAnchor()),
            self.content.trailingAnchor().constraintEqualToAnchor_(guide.trailingAnchor()),
            self.content.topAnchor().constraintEqualToAnchor_(guide.topAnchor()),
            self.content.bottomAnchor().constraintEqualToAnchor_(guide.bottomAnchor()),
        ])

        self.icon = A.NSImageView.imageViewWithImage_(_app_image())
        self.icon.setImageScaling_(A.NSImageScaleProportionallyUpOrDown)
        self.icon.setAccessibilityElement_(False)
        self.heading = A.NSTextField.wrappingLabelWithString_(f"RF Map Viewer {version} is ready to install")
        self.heading.setFont_(A.NSFont.systemFontOfSize_weight_(16, A.NSFontWeightSemibold))
        self.heading.setTextColor_(A.NSColor.labelColor())
        message = f"You’re using version {APP_DISPLAY_VERSION}. Updating now will restart RF Map Viewer."
        if scheduled:
            message += " The update is scheduled for the next time you quit."
        self.detail = A.NSTextField.wrappingLabelWithString_(message)
        self.detail.setFont_(A.NSFont.systemFontOfSize_(13))
        self.detail.setTextColor_(A.NSColor.secondaryLabelColor())
        for control in (self.icon, self.heading, self.detail):
            control.setTranslatesAutoresizingMaskIntoConstraints_(False)
            self.content.addSubview_(control)

        skip_button = self._add_button("skip", "Skip This Version")
        skip_button.setBordered_(False)
        skip_button.setContentTintColor_(A.NSColor.secondaryLabelColor())
        later_button = self._add_button("quit", "Update on Quit")
        now_button = self._add_button("now", "Update Now")
        now_button.setKeyEquivalent_("\r")
        self.native_window.setDefaultButtonCell_(now_button.cell())
        self.native_window.setInitialFirstResponder_(now_button)
        skip_button.setNextKeyView_(later_button)
        later_button.setNextKeyView_(now_button)
        now_button.setNextKeyView_(skip_button)

        c = self.content
        A.NSLayoutConstraint.activateConstraints_([
            self.icon.leadingAnchor().constraintEqualToAnchor_constant_(c.leadingAnchor(), 23),
            self.icon.topAnchor().constraintEqualToAnchor_constant_(c.topAnchor(), 23),
            self.icon.widthAnchor().constraintEqualToConstant_(58),
            self.icon.heightAnchor().constraintEqualToConstant_(58),
            self.heading.leadingAnchor().constraintEqualToAnchor_constant_(self.icon.trailingAnchor(), 15),
            self.heading.topAnchor().constraintEqualToAnchor_constant_(c.topAnchor(), 24),
            self.heading.trailingAnchor().constraintEqualToAnchor_constant_(c.trailingAnchor(), -22),
            self.detail.leadingAnchor().constraintEqualToAnchor_(self.heading.leadingAnchor()),
            self.detail.trailingAnchor().constraintEqualToAnchor_(self.heading.trailingAnchor()),
            self.detail.topAnchor().constraintEqualToAnchor_constant_(self.heading.bottomAnchor(), 5),
            skip_button.leadingAnchor().constraintEqualToAnchor_constant_(c.leadingAnchor(), 15),
            skip_button.centerYAnchor().constraintEqualToAnchor_(now_button.centerYAnchor()),
            skip_button.heightAnchor().constraintGreaterThanOrEqualToConstant_(28),
            later_button.trailingAnchor().constraintEqualToAnchor_constant_(now_button.leadingAnchor(), -8),
            later_button.centerYAnchor().constraintEqualToAnchor_(now_button.centerYAnchor()),
            now_button.trailingAnchor().constraintEqualToAnchor_constant_(c.trailingAnchor(), -18),
            now_button.bottomAnchor().constraintEqualToAnchor_constant_(c.bottomAnchor(), -16),
        ])
        # Native first responders handle key equivalents. Tk also routes keys
        # here when it owns first responder immediately after opening a new window.
        self.bind("<Return>", lambda event: self._keyboard_action(update_now))
        self.bind("<Escape>", lambda event: self._keyboard_action(close))
        self.bind("<Command-w>", lambda event: self._keyboard_action(close))
        self.bind("<Tab>", lambda event: self.cycle_focus(1))
        self.bind("<Shift-Tab>", lambda event: self.cycle_focus(-1))
        self.bind("<space>", self.activate_focused)
        self.deiconify()
        self.lift()
        self.focus_set()
        host.layoutSubtreeIfNeeded()

    @staticmethod
    def _keyboard_action(callback):
        callback()
        return "break"

    def _add_button(self, key, title):
        button = A.NSButton.buttonWithTitle_target_action_(title, self.actions, "choose:")
        button.setIdentifier_(key)
        button.setAccessibilityIdentifier_(f"software-update-{key}")
        button.setAccessibilityLabel_(title)
        button.setTranslatesAutoresizingMaskIntoConstraints_(False)
        self.content.addSubview_(button)
        self.buttons[key] = button
        return button

    def cycle_focus(self, step):
        controls = list(self.buttons.values())
        focused = self.native_window.firstResponder()
        index = controls.index(focused) if focused in controls else controls.index(self.buttons["now"])
        self.native_window.makeFirstResponder_(controls[(index + step) % len(controls)])
        return "break"

    def activate_focused(self, _event):
        focused = self.native_window.firstResponder()
        if focused in self.buttons.values():
            focused.performClick_(None)
        return "break"

    def destroy(self):
        self.events.close()
        self.native_window.setDefaultButtonCell_(None)
        self.content.removeFromSuperview()
        super().destroy()


def show_update_notice(title, message, *, error=False):
    alert = A.NSAlert.alloc().init()
    alert.setAlertStyle_(A.NSAlertStyleWarning if error else A.NSAlertStyleInformational)
    alert.setIcon_(_app_image())
    alert.setMessageText_(title)
    alert.setInformativeText_(message)
    alert.addButtonWithTitle_("OK")
    alert.runModal()
