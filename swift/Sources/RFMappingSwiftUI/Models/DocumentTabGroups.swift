import Foundation
import Observation

enum TabGroupColor: String, CaseIterable {
    case blue, teal, green, orange, red, pink, purple, gray
}

struct DocumentTabGroup: Identifiable, Equatable {
    let id: Int
    var name: String
    var color: TabGroupColor
    var folded = false
}

/// Group labels outlive the optional sync engine and may span more than one native window.
@Observable
final class DocumentTabGroups {
    private(set) var groups: [DocumentTabGroup] = []
    private(set) var membership: [UUID: Int] = [:]
    private var nextID = 1

    func group(for document: UUID) -> DocumentTabGroup? {
        groups.first { $0.id == membership[document] }
    }

    func members(of group: Int) -> Set<UUID> {
        Set(membership.compactMap { $0.value == group ? $0.key : nil })
    }

    func create(name: String, color: TabGroupColor, including document: UUID) {
        let id = nextID
        nextID += 1
        groups.append(DocumentTabGroup(id: id, name: name, color: color))
        assign(document, to: id)
    }

    func edit(_ id: Int, name: String, color: TabGroupColor) {
        guard let index = groups.firstIndex(where: { $0.id == id }) else { return }
        groups[index].name = name
        groups[index].color = color
    }

    func reveal(_ document: UUID) {
        if let index = groups.firstIndex(where: { $0.id == membership[document] && $0.folded }) {
            groups[index].folded = false
        }
    }

    /// Cycle once, keeping the active document on screen if every tab is folded.
    func toggleFold(_ id: Int, active: UUID, tabs: [UUID]) -> UUID? {
        guard let index = groups.firstIndex(where: { $0.id == id }) else { return nil }
        groups[index].folded.toggle()
        guard groups[index].folded, membership[active] == id,
              let start = tabs.firstIndex(of: active) else { return nil }
        for offset in 1..<tabs.count {
            let candidate = tabs[(start + offset) % tabs.count]
            if group(for: candidate)?.folded != true { return candidate }
        }
        return nil
    }

    func assign(_ document: UUID, to id: Int?) {
        membership[document] = id
        prune()
    }

    func createDefault(including document: UUID) {
        let names = Set(groups.map(\.name))
        while names.contains("Group \(nextID)") { nextID += 1 }
        let colors = TabGroupColor.allCases
        create(name: "Group \(nextID)", color: colors[(nextID - 1) % colors.count], including: document)
    }

    private func prune() {
        let used = Set(membership.values)
        groups.removeAll { !used.contains($0.id) }
    }
}
