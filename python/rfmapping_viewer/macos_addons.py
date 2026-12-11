"""AppKit presentation for the desktop add-on catalog."""

import weakref

import AppKit as A
import objc
from Foundation import NSObject
from objc import super

from rfmapping_viewer.native_actions import TkActionQueue
from rfmapping_viewer.tk_support import macos_window


_ROW_HEIGHT = 70
_INSET = 14
_TINTS = {
    "purple": A.NSColor.systemPurpleColor,
    "blue": A.NSColor.systemBlueColor,
    "teal": A.NSColor.systemTealColor,
}
_RESIZE = A.NSViewWidthSizable | A.NSViewHeightSizable


class RFAddonDocumentView(A.NSView):
    def isFlipped(self):
        return True


class RFAddonContentView(RFAddonDocumentView):
    def drawRect_(self, rect):
        A.NSColor.windowBackgroundColor().setFill()
        A.NSRectFill(rect)

    def cancelOperation_(self, sender):
        view = self.presenter()
        view.events.submit(view.owner.request_close)

    def performKeyEquivalent_(self, event):
        modifiers = event.modifierFlags()
        command = modifiers & A.NSEventModifierFlagCommand
        other = modifiers & (A.NSEventModifierFlagControl | A.NSEventModifierFlagOption | A.NSEventModifierFlagShift)
        if event.keyCode() == 53 or (command and not other and event.charactersIgnoringModifiers() == "w"):
            self.cancelOperation_(self)
            return True
        return super().performKeyEquivalent_(event)


class RFAddonActions(NSObject, protocols=[objc.protocolNamed("NSToolbarDelegate")]):
    @objc.IBAction
    def sources_(self, sender):
        self.presenter().show_sources(sender)

    @objc.IBAction
    def selectSource_(self, sender):
        view = self.presenter()
        view.events.submit(view.owner.select_source, str(sender.representedObject()))

    @objc.IBAction
    def addSource_(self, sender):
        view = self.presenter()
        view.events.submit(view.owner.add_source)

    @objc.IBAction
    def removeSource_(self, sender):
        view = self.presenter()
        view.events.submit(view.owner.remove_source)

    @objc.IBAction
    def developerGuide_(self, sender):
        view = self.presenter()
        view.events.submit(view.owner.open_developer_guide)

    @objc.IBAction
    def refresh_(self, sender):
        view = self.presenter()
        view.events.submit(view.refresh)

    @objc.IBAction
    def install_(self, sender):
        view = self.presenter()
        view.events.submit(view.install, str(sender.identifier()))

    @objc.IBAction
    def options_(self, sender):
        self.presenter().show_options(sender)

    @objc.IBAction
    def toggleOutput_(self, sender):
        view = self.presenter()
        view.events.submit(view.owner._toggle_output, str(sender.representedObject()))

    @objc.IBAction
    def remove_(self, sender):
        self.presenter().confirm_removal(str(sender.representedObject()))

    def toolbarDefaultItemIdentifiers_(self, toolbar):
        return [A.NSToolbarFlexibleSpaceItemIdentifier, "RFAddonSources", "RFAddonsRefresh"]

    def toolbarAllowedItemIdentifiers_(self, toolbar):
        return self.toolbarDefaultItemIdentifiers_(toolbar)

    def toolbar_itemForItemIdentifier_willBeInsertedIntoToolbar_(self, toolbar, identifier, inserted):
        if identifier == "RFAddonSources":
            item = A.NSToolbarItem.alloc().initWithItemIdentifier_(identifier)
            item.setLabel_("Sources")
            item.setView_(self.presenter().sources_button)
            return item
        if identifier != "RFAddonsRefresh":
            return None
        item = A.NSToolbarItem.alloc().initWithItemIdentifier_(identifier)
        item.setLabel_("Refresh Add-ons")
        item.setView_(self.presenter().toolbar_control)
        return item


def _symbol(name, size, weight=A.NSFontWeightMedium):
    image = A.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if image is None:
        image = A.NSImage.imageWithSystemSymbolName_accessibilityDescription_("puzzlepiece.extension", None)
    configuration = A.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weight)
    return image.imageWithSymbolConfiguration_(configuration)


def _box(frame, color, radius, *, border=False):
    box = A.NSBox.alloc().initWithFrame_(frame)
    box.setBoxType_(A.NSBoxCustom)
    box.setTitlePosition_(A.NSNoTitle)
    box.setContentViewMargins_((0, 0))
    box.setCornerRadius_(radius)
    box.setFillColor_(color)
    box.setBorderWidth_(1 if border else 0)
    if border:
        box.setBorderColor_(A.NSColor.separatorColor())
    return box


def _label(text, size, *, secondary=False, semibold=False):
    label = A.NSTextField.labelWithString_(text)
    weight = A.NSFontWeightSemibold if semibold else A.NSFontWeightRegular
    label.setFont_(A.NSFont.systemFontOfSize_weight_(size, weight))
    label.setTextColor_(A.NSColor.secondaryLabelColor() if secondary else A.NSColor.labelColor())
    label.setLineBreakMode_(A.NSLineBreakByTruncatingTail)
    label.setMaximumNumberOfLines_(1)
    return label


class NativeAddonsView:
    def __init__(self, owner, refresh, install, remove):
        self.owner = owner
        self.events = TkActionQueue(owner)
        self.refresh = refresh
        self.install = install
        self.remove = remove
        self.items = {}
        self.installed = {}
        self.rows = {}
        self.buttons = {}
        self.alert = None
        self.window = macos_window(owner)
        self.actions = RFAddonActions.alloc().init()
        self.actions.presenter = weakref.ref(self)
        self._setup_toolbar()

        host = self.window.contentView()
        self.content = RFAddonContentView.alloc().initWithFrame_(host.bounds())
        self.content.presenter = weakref.ref(self)
        host.addSubview_positioned_relativeTo_(self.content, A.NSWindowAbove, None)
        # Tk owns the content view. The layout guide excludes the unified toolbar
        # even when the Tk window uses a full-size content view.
        self.content.setTranslatesAutoresizingMaskIntoConstraints_(False)
        guide = self.window.contentLayoutGuide()
        A.NSLayoutConstraint.activateConstraints_([
            self.content.leadingAnchor().constraintEqualToAnchor_(guide.leadingAnchor()),
            self.content.trailingAnchor().constraintEqualToAnchor_(guide.trailingAnchor()),
            self.content.topAnchor().constraintEqualToAnchor_(guide.topAnchor()),
            self.content.bottomAnchor().constraintEqualToAnchor_(guide.bottomAnchor()),
        ])
        host.layoutSubtreeIfNeeded()
        self.scroll = A.NSScrollView.alloc().initWithFrame_(self.content.bounds())
        self.scroll.setAutoresizingMask_(_RESIZE)
        self.scroll.setBorderType_(A.NSNoBorder)
        self.scroll.setDrawsBackground_(False)
        self.scroll.setHasVerticalScroller_(True)
        self.scroll.setAutohidesScrollers_(True)
        self.content.addSubview_(self.scroll)
        self.document = RFAddonDocumentView.alloc().initWithFrame_(self.scroll.contentView().bounds())
        self.document.setAutoresizingMask_(A.NSViewWidthSizable)
        self.scroll.setDocumentView_(self.document)

        self.group = _box(((0, 0), (0, 0)), A.NSColor.controlBackgroundColor(), 10, border=True)
        self.group.setAutoresizingMask_(A.NSViewWidthSizable)
        self.group.setHidden_(True)
        self.document.addSubview_(self.group)
        self.empty = A.NSTextField.wrappingLabelWithString_("")
        self.empty.setAlignment_(A.NSTextAlignmentCenter)
        self.empty.setTextColor_(A.NSColor.secondaryLabelColor())
        self.empty.setFont_(A.NSFont.systemFontOfSize_(13))
        self.empty.setTranslatesAutoresizingMaskIntoConstraints_(False)
        self.content.addSubview_(self.empty)
        A.NSLayoutConstraint.activateConstraints_([
            self.empty.centerXAnchor().constraintEqualToAnchor_(self.content.centerXAnchor()),
            self.empty.centerYAnchor().constraintEqualToAnchor_(self.content.centerYAnchor()),
            self.empty.widthAnchor().constraintEqualToAnchor_multiplier_(self.content.widthAnchor(), 0.8),
        ])

    def _setup_toolbar(self):
        self.sources_button = A.NSButton.buttonWithTitle_target_action_("Sources", self.actions, "sources:")
        self.sources_button.setAccessibilityIdentifier_("addons-sources")
        self.sources_button.setToolTip_("Choose or manage add-on sources")
        self.sources_button.sizeToFit()
        self.toolbar_control = A.NSView.alloc().initWithFrame_(((0, 0), (34, 28)))
        self.refresh_button = A.NSButton.buttonWithImage_target_action_(
            _symbol("arrow.clockwise", 14), self.actions, "refresh:")
        self.refresh_button.setFrame_(self.toolbar_control.bounds())
        self.refresh_button.setBordered_(False)
        self.refresh_button.setToolTip_("Refresh Add-ons")
        self.refresh_button.setAccessibilityLabel_("Refresh Add-ons")
        self.refresh_button.setAccessibilityIdentifier_("addons-refresh")
        self.toolbar_control.addSubview_(self.refresh_button)
        self.progress = A.NSProgressIndicator.alloc().initWithFrame_(((9, 6), (16, 16)))
        self.progress.setStyle_(A.NSProgressIndicatorStyleSpinning)
        self.progress.setControlSize_(A.NSControlSizeSmall)
        self.progress.setDisplayedWhenStopped_(False)
        self.toolbar_control.addSubview_(self.progress)

        self.toolbar = A.NSToolbar.alloc().initWithIdentifier_("RFMapAddonsToolbar")
        self.toolbar.setAllowsUserCustomization_(False)
        self.toolbar.setDisplayMode_(A.NSToolbarDisplayModeIconOnly)
        self.toolbar.setDelegate_(self.actions)
        self.window.setToolbarStyle_(A.NSWindowToolbarStyleUnified)
        self.window.setToolbar_(self.toolbar)
        self.window.setTitle_("Add-ons")

    def update(self, items, installed, busy, status, *, installing=False):
        if self.items != items or self.installed != installed:
            self._rebuild(items, installed)
        for button in self.buttons.values():
            button.setEnabled_(not busy)
        self.sources_button.setEnabled_(not installing)
        self.refresh_button.setHidden_(busy)
        if busy:
            self.progress.setAccessibilityLabel_(status or "Checking for Updates")
            self.progress.startAnimation_(None)
        else:
            self.progress.stopAnimation_(None)
        # Surface errors in the window as well as the toolbar accessibility text.
        self.window.setSubtitle_(status if items or busy else "")
        self.refresh_button.setToolTip_(status or "Refresh Add-ons")
        self.empty.setStringValue_(("" if busy else status) or ("Checking for add-ons…" if busy else "No add-ons available."))
        self.empty.setHidden_(bool(items))
        self.group.setHidden_(not items)

    def _rebuild(self, items, installed):
        responder = self.window.firstResponder()
        focused = next((key for key, control in self.buttons.items() if control == responder), None)
        for row in self.rows.values():
            row.removeFromSuperview()
        self.rows.clear()
        self.buttons.clear()
        self.items = dict(items)
        self.installed = dict(installed)
        entries = sorted(items.values(), key=lambda item: item.name.casefold())
        width = self.scroll.contentView().bounds().size.width
        height = len(entries) * _ROW_HEIGHT
        self.document.setFrameSize_((width, height + 2 * _INSET + 2))
        self.group.setFrame_(((_INSET, _INSET), (max(1, width - 2 * _INSET), height + 2)))
        body = self.group.contentView()
        width = body.bounds().size.width
        for index, item in enumerate(entries):
            row = A.NSView.alloc().initWithFrame_(((0, height - (index + 1) * _ROW_HEIGHT), (width, _ROW_HEIGHT)))
            row.setAutoresizingMask_(A.NSViewWidthSizable)
            row.setIdentifier_(f"addon-{item.id}")
            body.addSubview_(row)
            self.rows[item.id] = row
            self._fill_row(row, item, installed.get(item.id), index > 0)
        if focused:
            button = self.buttons.get(focused) or next(
                (button for (key, _), button in self.buttons.items() if key == focused[0]), None)
            if button is not None:
                self.window.makeFirstResponder_(button)
                button.scrollRectToVisible_(button.bounds())

    def _fill_row(self, row, item, current, separator):
        color = _TINTS.get(item.tint, A.NSColor.systemIndigoColor)()
        tile = _box(A.NSZeroRect, color.colorWithAlphaComponent_(0.14), 8)
        image = A.NSImageView.imageViewWithImage_(_symbol(item.symbol, 18))
        image.setContentTintColor_(color)
        image.setAccessibilityElement_(False)
        image.setTranslatesAutoresizingMaskIntoConstraints_(False)
        tile.contentView().addSubview_(image)

        labels = (
            _label(item.name, 13, semibold=True),
            _label(item.description, 12, secondary=True),
            _label(item.version_label(current), 11, secondary=True),
        )
        details = A.NSStackView.stackViewWithViews_(labels)
        details.setOrientation_(A.NSUserInterfaceLayoutOrientationVertical)
        details.setAlignment_(A.NSLayoutAttributeLeading)
        details.setSpacing_(2)
        horizontal = A.NSLayoutConstraintOrientationHorizontal
        details.setHuggingPriority_forOrientation_(249, horizontal)
        for label in labels:
            label.setToolTip_(label.stringValue())
            label.setContentCompressionResistancePriority_forOrientation_(249, horizontal)
            label.widthAnchor().constraintLessThanOrEqualToAnchor_(details.widthAnchor()).setActive_(True)

        controls = []
        if item.compatible and (current is None or item.update_available(current)):
            title = "Get" if current is None else "Update"
            button = A.NSButton.buttonWithTitle_target_action_(title, self.actions, "install:")
            button.setBezelStyle_(A.NSBezelStyleRounded)
            button.setControlSize_(A.NSControlSizeSmall)
            button.widthAnchor().constraintGreaterThanOrEqualToConstant_(60).setActive_(True)
            controls.append(self._register_button(button, item, title.lower(), f"{title} {item.name}"))
        if current and current.source_url == item.source_url:
            button = A.NSButton.buttonWithImage_target_action_(_symbol("ellipsis.circle", 16), self.actions, "options:")
            button.setBordered_(False)
            button.setContentTintColor_(A.NSColor.secondaryLabelColor())
            controls.append(self._register_button(button, item, "info", f"More options for {item.name}"))

        # Give extra width to the description and keep the actions at their native size.
        for view in (tile, details, *controls):
            view.setTranslatesAutoresizingMaskIntoConstraints_(False)
            row.addSubview_(view)
        trailing = row.trailingAnchor()
        gap = _INSET
        for control in reversed(controls):
            control.setContentHuggingPriority_forOrientation_(A.NSLayoutPriorityDefaultHigh, horizontal)
            control.trailingAnchor().constraintEqualToAnchor_constant_(trailing, -gap).setActive_(True)
            control.centerYAnchor().constraintEqualToAnchor_(row.centerYAnchor()).setActive_(True)
            trailing = control.leadingAnchor()
            gap = 4
        A.NSLayoutConstraint.activateConstraints_([
            tile.leadingAnchor().constraintEqualToAnchor_constant_(row.leadingAnchor(), _INSET),
            tile.centerYAnchor().constraintEqualToAnchor_(row.centerYAnchor()),
            tile.widthAnchor().constraintEqualToConstant_(34),
            tile.heightAnchor().constraintEqualToAnchor_(tile.widthAnchor()),
            image.centerXAnchor().constraintEqualToAnchor_(tile.contentView().centerXAnchor()),
            image.centerYAnchor().constraintEqualToAnchor_(tile.contentView().centerYAnchor()),
            details.leadingAnchor().constraintEqualToAnchor_constant_(tile.trailingAnchor(), _INSET),
            details.centerYAnchor().constraintEqualToAnchor_(row.centerYAnchor()),
            details.trailingAnchor().constraintEqualToAnchor_constant_(trailing, -_INSET),
        ])
        if separator:
            rule = A.NSBox.alloc().init()
            rule.setBoxType_(A.NSBoxSeparator)
            rule.setTranslatesAutoresizingMaskIntoConstraints_(False)
            row.addSubview_(rule)
            A.NSLayoutConstraint.activateConstraints_([
                rule.topAnchor().constraintEqualToAnchor_(row.topAnchor()),
                rule.leadingAnchor().constraintEqualToAnchor_(details.leadingAnchor()),
                rule.trailingAnchor().constraintEqualToAnchor_constant_(row.trailingAnchor(), -_INSET),
            ])

    def _register_button(self, button, item, action, label):
        button.setIdentifier_(item.id)
        button.setAccessibilityIdentifier_(f"addon-{item.id}-{action}")
        button.setAccessibilityLabel_(label)
        button.setToolTip_(label)
        self.buttons[item.id, action] = button
        return button

    def show_options(self, sender):
        menu = A.NSMenu.alloc().initWithTitle_("")
        item = self.installed.get(str(sender.identifier()))
        if item is not None and "output_workspace" in item.contributes:
            title = "Disable Output" if item.output_enabled else "Enable Output"
            toggle = menu.addItemWithTitle_action_keyEquivalent_(title, "toggleOutput:", "")
            toggle.setTarget_(self.actions)
            toggle.setRepresentedObject_(sender.identifier())
        remove = menu.addItemWithTitle_action_keyEquivalent_("Remove…", "remove:", "")
        remove.setTarget_(self.actions)
        remove.setRepresentedObject_(sender.identifier())
        menu.popUpMenuPositioningItem_atLocation_inView_(None, (0, 0), sender)

    def sources_menu(self):
        menu = A.NSMenu.alloc().initWithTitle_("Sources")
        for key, label in self.owner.source_choices():
            item = menu.addItemWithTitle_action_keyEquivalent_(label, "selectSource:", "")
            item.setTarget_(self.actions)
            item.setRepresentedObject_(key)
            item.setState_(A.NSControlStateValueOn if key == self.owner.source else A.NSControlStateValueOff)
        menu.addItem_(A.NSMenuItem.separatorItem())
        menu.addItemWithTitle_action_keyEquivalent_("Add Source…", "addSource:", "").setTarget_(self.actions)
        if self.owner.source in self.owner.sources:
            menu.addItemWithTitle_action_keyEquivalent_("Remove This Source", "removeSource:", "").setTarget_(self.actions)
        menu.addItem_(A.NSMenuItem.separatorItem())
        menu.addItemWithTitle_action_keyEquivalent_("Add-on Developer Guide", "developerGuide:", "").setTarget_(self.actions)
        return menu

    def show_sources(self, sender):
        self.sources_menu().popUpMenuPositioningItem_atLocation_inView_(None, (0, 0), sender)

    def confirm_removal(self, key):
        item = self.installed.get(key)
        if item is None or self.alert is not None:
            return
        self.alert = A.NSAlert.alloc().init()
        self.alert.setMessageText_(f"Remove {item.name}?")
        self.alert.setInformativeText_("You can download this add-on again at any time.")
        cancel = self.alert.addButtonWithTitle_("Cancel")
        cancel.setKeyEquivalent_("\r")
        delete = self.alert.addButtonWithTitle_("Remove")
        delete.setHasDestructiveAction_(True)

        def completed(response):
            self.alert = None
            if response == A.NSAlertSecondButtonReturn and self.window is not None:
                self.events.submit(self.remove, key)

        self.alert.beginSheetModalForWindow_completionHandler_(self.window, completed)

    def detach(self):
        if self.window is None:
            return
        if self.alert is not None:
            self.window.endSheet_returnCode_(self.alert.window(), A.NSAlertFirstButtonReturn)
        self.events.close()
        self.toolbar.setDelegate_(None)
        self.window.setToolbar_(None)
        self.content.removeFromSuperview()
        self.window = None
