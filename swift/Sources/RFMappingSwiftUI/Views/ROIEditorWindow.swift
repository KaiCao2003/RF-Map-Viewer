import AppKit
import SwiftUI

@MainActor
final class ROIEditorWindows: NSObject, NSWindowDelegate, ObservableObject {
    static let shared = ROIEditorWindows()
    @Published private var windows: [UUID: (window: NSWindow, model: ROIEditorModel)] = [:]
    private var opening = Set<UUID>()

    func open(document: UUID) async {
        if let entry = windows[document] {
            entry.window.makeKeyAndOrderFront(nil)
            return
        }
        guard let store = DocumentSyncRegistry.shared.store(for: document),
              let source = store.data?.url, opening.insert(document).inserted else { return }
        defer { opening.remove(document) }
        do {
            var editor = try await ROIEditorModel.load(for: store)
            if editor == nil, store.probeGeometry == nil, store.data?.url == source,
               DocumentSyncRegistry.shared.store(for: document) != nil {
                store.chooseCompanion(.probe)
                if store.probeGeometry != nil { editor = try await ROIEditorModel.load(for: store) }
            }
            guard let model = editor, DocumentSyncRegistry.shared.store(for: document) === store,
                  ViewerAddOns.shared.isEnabled("roi") else { return }
            let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 990, height: 775),
                                  styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
            window.title = "Annotate ROI · \(model.name) · \(model.geometry.probeName)"
            window.isReleasedWhenClosed = false
            window.tabbingMode = .disallowed
            window.delegate = self
            windows[document] = (window, model)
            let view = ROIEditorView(model: model, changeName: { [weak window] in
                if Self.changeName(model) { window?.title = "Annotate ROI · \(model.name) · \(model.geometry.probeName)" }
            }, close: { [weak window] in window?.performClose(nil) })
            window.contentView = NSHostingView(rootView: view)
            window.center()
            window.makeKeyAndOrderFront(nil)
        } catch { NSApp.presentError(error) }
    }

    func editor(for document: UUID) -> ROIEditorModel? { windows[document]?.model }

    @discardableResult
    func close(document: UUID) -> Bool {
        windows[document]?.window.performClose(nil)
        return windows[document] == nil
    }

    func discard(document: UUID) { windows[document]?.window.close() }

    func confirmQuit() -> Bool {
        windows.values.allSatisfy { Self.confirmClose($0.model) }
    }

    func closeAfterConfirmation() {
        for entry in windows.values { entry.window.close() }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard let entry = windows.values.first(where: { $0.window === sender }) else { return true }
        return Self.confirmClose(entry.model)
    }

    func windowWillClose(_ notification: Notification) {
        guard let window = notification.object as? NSWindow,
              let entry = windows.first(where: { $0.value.window === window }) else { return }
        windows.removeValue(forKey: entry.key)
        window.contentView = nil
    }

    private static func changeName(_ model: ROIEditorModel) -> Bool {
        let alert = NSAlert()
        alert.messageText = "Choose a region"
        alert.informativeText = "Enter a name to open or create a selection in this session’s data folder."
        let field = NSTextField(string: model.name)
        field.frame.size = NSSize(width: 300, height: 24)
        alert.accessoryView = field
        alert.window.initialFirstResponder = field
        alert.addButton(withTitle: "Open")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return false }
        do {
            let name = try ADNSelection.normalizedName(field.stringValue)
            guard name != model.name, confirmClose(model) else { return false }
            try model.changeName(name)
            return true
        } catch {
            NSApp.presentError(error)
            return false
        }
    }

    private static func confirmClose(_ model: ROIEditorModel) -> Bool {
        guard model.dirty else { return true }
        let alert = NSAlert()
        alert.messageText = "Save changes to \(model.name)?"
        alert.informativeText = model.url.path
        alert.addButton(withTitle: "Save")
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Discard Changes").hasDestructiveAction = true
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            do { try model.save(); return true }
            catch { NSApp.presentError(error); return false }
        case .alertThirdButtonReturn: return true
        default: return false
        }
    }
}

/// Keep the document open until its editor has saved or explicitly discarded
/// pending changes. A will-close notification would be too late to cancel.
struct ROIEditingGuard: ViewModifier {
    let document: UUID
    @ObservedObject private var editors = ROIEditorWindows.shared
    @Environment(\.dismiss) private var dismiss

    func body(content: Content) -> some View {
        let model = editors.editor(for: document)
        content.dismissalConfirmationDialog("Save changes to \(model?.name ?? "ROI")?",
                                           shouldPresent: model?.dirty == true) {
            Button("Save") {
                do {
                    try model?.save()
                    dismiss()
                } catch { NSApp.presentError(error) }
            }
            Button("Discard Changes", role: .destructive) {
                editors.discard(document: document)
                dismiss()
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(model?.url.path ?? "")
        }
    }
}
