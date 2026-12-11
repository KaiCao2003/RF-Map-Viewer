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

    func toggleFold(_ id: Int) {
        guard let index = groups.firstIndex(where: { $0.id == id }) else { return }
        groups[index].folded.toggle()
    }

    func assign(_ document: UUID, to id: Int?) {
        membership[document] = id
        prune()
    }

    func setPartners(_ partners: Set<UUID>, for source: UUID) {
        if membership[source] == nil {
            create(name: "Group \(nextID)", color: TabGroupColor.allCases[(nextID - 1) % TabGroupColor.allCases.count], including: source)
        }
        guard let id = membership[source] else { return }
        let selected = partners.union([source])
        for released in members(of: id).subtracting(selected) { membership[released] = nil }
        for assigned in selected { membership[assigned] = id }
        prune()
    }

    private func prune() {
        let used = Set(membership.values)
        groups.removeAll { !used.contains($0.id) }
    }
}
