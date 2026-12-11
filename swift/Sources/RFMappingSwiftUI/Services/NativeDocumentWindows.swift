import AppKit
import Observation

/// Keeps native tab placement separate from the named groups used for comparison.
@MainActor
@Observable
final class NativeDocumentWindows {
    static let shared = NativeDocumentWindows()
    static let openInTabsKey = "rfmapping.openInTabs"

    private final class Entry {
        weak var window: NSWindow?
        var tabsObserver: NSKeyValueObservation?
        init(_ window: NSWindow) { self.window = window }
    }
    @ObservationIgnored private var entries: [UUID: Entry] = [:]
    @ObservationIgnored private var pendingParents: [UUID: UUID] = [:]
    private(set) var revision = 0

    var activeID: UUID? {
        let window = NSApp.keyWindow?.sheetParent ?? NSApp.keyWindow ?? NSApp.mainWindow
        if let focused = entries.first(where: { $0.value.window === window }) { return focused.key }
        for window in NSApp.orderedWindows {
            if let document = entries.first(where: { $0.value.window === window }) { return document.key }
        }
        return nil
    }

    func attach(_ window: NSWindow, id: UUID, beside owner: UUID?) {
        guard entries[id]?.window !== window else { return }
        let entry = Entry(window)
        entries[id] = entry
        window.tabbingIdentifier = "RFMapViewer.Documents"
        if let owner { pendingParents[id] = owner }
        joinReadyTabs()
        entry.tabsObserver = window.observe(\.tabbedWindows, options: [.new]) { [weak self] _, _ in
            Task { @MainActor in self?.revision &+= 1 }
        }
        revision &+= 1
    }

    private func joinReadyTabs() {
        // A restored scene can mount its child before its parent. Resolve chains in document order.
        var joined: Bool
        repeat {
            joined = false
            for (child, owner) in pendingParents where pendingParents[owner] == nil {
                guard let parent = entries[owner]?.window, let window = entries[child]?.window else { continue }
                pendingParents[child] = nil
                parent.addTabbedWindow(window, ordered: .above)
                window.makeKeyAndOrderFront(nil)
                joined = true
            }
        } while joined
    }

    func remove(_ id: UUID) {
        pendingParents = pendingParents.filter { $0.key != id && $0.value != id }
        entries.removeValue(forKey: id)?.tabsObserver?.invalidate()
        revision &+= 1
    }

    func siblings(of id: UUID) -> [UUID] {
        _ = revision
        guard let window = entries[id]?.window else { return [id] }
        return (window.tabbedWindows ?? [window]).compactMap { item in
            entries.first { $0.value.window === item }?.key
        }
    }

    func attachInspector(_ inspector: NSWindow, to id: UUID) {
        guard let owner = entries[id]?.window, inspector.parent !== owner else { return }
        owner.addChildWindow(inspector, ordered: .above)
    }

    func activate(_ id: UUID) {
        guard let window = entries[id]?.window else { return }
        window.tabGroup?.selectedWindow = window
        window.deminiaturize(nil)
        window.makeKeyAndOrderFront(nil)
    }

    func move(_ id: UUID, before other: UUID) {
        guard id != other, let window = entries[id]?.window, let target = entries[other]?.window else { return }
        if let group = target.tabGroup, let targetIndex = group.windows.firstIndex(of: target) {
            let fromIndex = group.windows.firstIndex(of: window)
            let index = fromIndex.map { $0 < targetIndex ? targetIndex - 1 : targetIndex } ?? targetIndex
            group.insertWindow(window, at: index)
        } else {
            target.addTabbedWindow(window, ordered: .below)
        }
        revision &+= 1
    }
}
