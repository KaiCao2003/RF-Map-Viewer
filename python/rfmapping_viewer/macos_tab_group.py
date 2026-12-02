"""Anchor the document group editor to its tab using an AppKit popover."""

import weakref

import AppKit as A
import objc
from Foundation import NSObject

from rfmapping_viewer.document_tab_strip import GROUP_COLORS
from rfmapping_viewer.native_actions import TkActionQueue
from rfmapping_viewer.tk_support import macos_window


class RFTabGroupActions(NSObject, protocols=[objc.protocolNamed("NSPopoverDelegate")]):
    @objc.IBAction
    def chooseColor_(self, sender):
        editor = self.editor()
        editor.color = str(sender.identifier())
        editor.update_swatches()

    @objc.IBAction
    def accept_(self, sender):
        self.editor().popover.performClose_(sender)

    def popoverDidClose_(self, _notification):
        editor = self.editor()
        editor.events.submit(editor.finish, str(editor.name.stringValue()).strip(), editor.color)


class GroupPopover:
    def __init__(self, workspace, bounds, name, color, on_save):
        self.events = TkActionQueue(workspace)
        self.on_save = on_save
        self.color = color
        self.actions = RFTabGroupActions.alloc().init()
        self.actions.editor = weakref.ref(self)
        self.popover = A.NSPopover.alloc().init()
        self.popover.setBehavior_(A.NSPopoverBehaviorTransient)
        self.popover.setDelegate_(self.actions)
        width, height = 248, 94
        view = A.NSView.alloc().initWithFrame_(((0, 0), (width, height)))
        controller = A.NSViewController.alloc().init()
        controller.setView_(view)
        self.popover.setContentViewController_(controller)
        self.popover.setContentSize_((width, height))

        self.name = A.NSTextField.alloc().initWithFrame_(((15, 52), (width - 30, 27)))
        self.name.setBezelStyle_(A.NSTextFieldRoundedBezel)
        self.name.setFont_(A.NSFont.systemFontOfSize_(14))
        self.name.setPlaceholderString_("Group name")
        self.name.setAccessibilityLabel_("Group name")
        self.name.setStringValue_(name)
        self.name.setTarget_(self.actions)
        self.name.setAction_("accept:")
        view.addSubview_(self.name)
        self.swatches = {}
        for index, label in enumerate(GROUP_COLORS):
            button = A.NSButton.alloc().initWithFrame_(((13 + 37 * index, 11), (34, 31)))
            button.setBordered_(False)
            button.setImagePosition_(A.NSImageOnly)
            button.setIdentifier_(label)
            button.setAccessibilityLabel_(label)
            button.setToolTip_(label)
            button.setTarget_(self.actions)
            button.setAction_("chooseColor:")
            view.addSubview_(button)
            self.swatches[label] = button
        self.update_swatches()

        host = macos_window(workspace).contentView()
        left, top, right, bottom = bounds
        local_x = workspace.bar.winfo_rootx() - workspace.winfo_rootx() + left
        offset_y = workspace.bar.winfo_rooty() - workspace.winfo_rooty()
        local_y = offset_y + top if host.isFlipped() else host.bounds().size.height - offset_y - bottom
        rect = ((local_x, local_y), (right - left, bottom - top))
        self.popover.showRelativeToRect_ofView_preferredEdge_(rect, host, A.NSRectEdgeMinY)
        self.name.window().makeFirstResponder_(self.name)
        self.name.selectText_(None)

    def update_swatches(self):
        config = A.NSImageSymbolConfiguration.configurationWithPointSize_weight_(21, A.NSFontWeightMedium)
        for label, button in self.swatches.items():
            symbol = "checkmark.circle.fill" if label == self.color else "circle.fill"
            image = A.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, label)
            button.setImage_(image.imageWithSymbolConfiguration_(config))
            fill = GROUP_COLORS[label].lstrip("#")
            rgb = [int(fill[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            button.setContentTintColor_(A.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 1))
            button.setAccessibilityValue_("Selected" if label == self.color else "")

    def finish(self, name, color):
        self.events.close()
        self.on_save(name, color)

    def destroy(self):
        self.popover.setDelegate_(None)
        self.popover.close()
        self.events.close()
