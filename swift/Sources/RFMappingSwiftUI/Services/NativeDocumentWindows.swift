import AppKit
import Observation

enum DocumentTabSelection: Equatable {
    case next, previous, number(Int)

    func target(in tabs: [UUID], current: UUID) -> UUID? {
        guard tabs.count > 1, let index = tabs.firstIndex(of: current) else { return nil }
        switch self {
        case .next: return tabs[(index + 1) % tabs.count]
        case .previous: return tabs[(index + tabs.count - 1) % tabs.count]
        case .number(9): return tabs.last
        case .number(let n): return (1...8).contains(n) && n <= tabs.count ? tabs[n - 1] : nil
        }
    }
}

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
        _ = revision
        guard !entries.isEmpty else { return nil }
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
        DocumentSyncRegistry.shared.tabs.reveal(id)
        window.tabGroup?.selectedWindow = window
        window.deminiaturize(nil)
        window.makeKeyAndOrderFront(nil)
    }

    @discardableResult
    func select(_ selection: DocumentTabSelection, from current: UUID) -> Bool {
        guard let target = selection.target(in: siblings(of: current), current: current) else { return false }
        activate(target)
        return true
    }

    func move(_ id: UUID, onto other: UUID) {
        guard id != other, let window = entries[id]?.window, let target = entries[other]?.window else { return }
        if let group = target.tabGroup, let targetIndex = group.windows.firstIndex(of: target) {
            // Use the target's original slot even when dragging toward the last tab.
            group.insertWindow(window, at: targetIndex)
        } else {
            target.addTabbedWindow(window, ordered: .below)
        }
        activate(id)
        revision &+= 1
    }

    /// Menu and sync-picker assignments keep siblings together without
    /// pulling a tab out of a different window or changing the active tab.
    func place(_ id: UUID, afterGroup peers: Set<UUID>) {
        guard let window = entries[id]?.window, let group = window.tabGroup else { return }
        let others = group.windows.filter { $0 !== window }
        let neighbors = Set(peers.compactMap { entries[$0]?.window })
        guard let last = others.lastIndex(where: neighbors.contains), group.windows[last + 1] !== window else { return }
        let current = group.selectedWindow
        group.insertWindow(window, at: last + 1)
        if let current { group.selectedWindow = current }
        revision &+= 1
    }

    func close(_ id: UUID) {
        entries[id]?.window?.performClose(nil)
    }
}
