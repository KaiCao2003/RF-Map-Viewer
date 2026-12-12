import AppKit
import SwiftUI
import UniformTypeIdentifiers

private struct WorkspaceDocumentKey: FocusedValueKey { typealias Value = UUID }
extension FocusedValues {
    var workspaceDocumentID: UUID? {
        get { self[WorkspaceDocumentKey.self] }
        set { self[WorkspaceDocumentKey.self] = newValue }
    }
}

private extension TabGroupColor {
    var tint: Color {
        switch self {
        case .blue: .blue
        case .teal: .teal
        case .green: .green
        case .orange: .orange
        case .red: .red
        case .pink: .pink
        case .purple: .purple
        case .gray: .gray
        }
    }
}

struct DocumentTabStrip: View {
    let registry: DocumentSyncRegistry
    let document: UUID
    private let windows = NativeDocumentWindows.shared
    @ObservedObject private var addOns = ViewerAddOns.shared
    @AppStorage("rfmapping.openInTabs") private var openInTabs = false
    @State private var editing: UUID?
    @State private var editingExisting = false
    @State private var name = ""
    @State private var color = TabGroupColor.blue

    var body: some View {
        let tabs = windows.siblings(of: document)
        if tabs.count > 1 || registry.groupNumber(for: document) != nil || openInTabs ||
            !registry.candidates(for: document).isEmpty {
            tabStrip(tabs)
        }
    }

    private func tabStrip(_ tabs: [UUID]) -> some View {
        HStack(spacing: 8) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(tabs, id: \.self) { id in
                        let group = registry.tabs.group(for: id)
                        if let group, tabs.first(where: { registry.groupNumber(for: $0) == group.id }) == id {
                            Button {
                                if let next = registry.tabs.toggleFold(group.id, active: document, tabs: tabs) {
                                    windows.activate(next)
                                }
                            } label: {
                                Label(group.name, systemImage: group.folded ? "chevron.right" : "chevron.down")
                                    .foregroundStyle(group.color.tint)
                            }.contextMenu { Button("Edit Group…") { editGroup(for: id, existing: true) } }
                        }
                        if group?.folded != true {
                            Button { windows.activate(id) } label: {
                                Text(title(id)).lineLimit(1).truncationMode(.middle)
                                    .fontWeight(document == id ? .semibold : .regular)
                            }.contextMenu { groupingMenu(for: id) }
                                .draggable(id.uuidString)
                                .dropDestination(for: String.self) { items, _ in
                                    guard let raw = items.first, let moved = UUID(uuidString: raw),
                                          moved != id, registry.store(for: moved) != nil else { return false }
                                    registry.move(moved, onto: id)
                                    return true
                                }
                                .help(registry.store(for: id)?.data?.url.path ?? "")
                        }
                    }
                }
            }
            Button { Self.openTab(beside: document) } label: { Image(systemName: "plus") }
                .accessibilityLabel("Open RF map in new tab")
            Menu {
                ForEach(tabs, id: \.self) { id in
                    let path = registry.store(for: id)?.data?.url.path ?? title(id)
                    let labels = addOns.isEnabled("file_labels") ? registry.fileLabels(for: id) : []
                    let prefix = registry.tabs.group(for: id).map { [$0.name] } ?? []
                    Button((prefix + [path] + labels).joined(separator: " · ")) { windows.activate(id) }
                        .disabled(document == id)
                }
                Divider()
                groupingMenu(for: document)
            } label: { Image(systemName: "chevron.down") }
                .menuIndicator(.hidden).fixedSize().accessibilityLabel("Document tabs and groups")
        }
        .font(.caption).buttonStyle(.borderless)
        .padding(.horizontal, 12).padding(.vertical, 4).background(.bar)
        .sheet(isPresented: Binding(get: { editing != nil }, set: { if !$0 { editing = nil } })) {
            VStack(alignment: .leading, spacing: 14) {
                Text(editingExisting ? "Edit Tab Group" : "New Tab Group").font(.headline)
                TextField("Group name", text: $name)
                Picker("Color", selection: $color) {
                    ForEach(TabGroupColor.allCases, id: \.self) { item in Text(item.rawValue.capitalized).tag(item) }
                }
                HStack {
                    Spacer()
                    Button("Cancel") { editing = nil }.keyboardShortcut(.cancelAction)
                    Button("Save") { saveGroup() }.keyboardShortcut(.defaultAction)
                        .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }.padding(20).frame(width: 320)
        }
    }

    @ViewBuilder private func groupingMenu(for id: UUID) -> some View {
        Button("New Tab Group…") { editGroup(for: id, existing: false) }
        if !registry.tabs.groups.isEmpty {
            Menu("Move to Group") {
                ForEach(registry.tabs.groups) { group in
                    Button(group.name) { registry.assign(id, to: group.id) }
                        .disabled(registry.groupNumber(for: id) == group.id)
                }
            }
        }
        if registry.tabs.group(for: id) != nil {
            Button("Edit Group…") { editGroup(for: id, existing: true) }
            Button("Leave Group") { registry.leave(id) }
        }
        Divider()
        Button("Close Tab") { windows.close(id) }
    }

    private func title(_ id: UUID) -> String {
        registry.store(for: id)?.data?.url.lastPathComponent ?? "RF Map"
    }

    private func editGroup(for id: UUID, existing: Bool) {
        let group = existing ? registry.tabs.group(for: id) : nil
        name = group?.name ?? ""
        color = group?.color ?? .blue
        editingExisting = group != nil
        editing = id
    }

    private func saveGroup() {
        guard let editing else { return }
        let title = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if editingExisting, let group = registry.tabs.group(for: editing) {
            registry.tabs.edit(group.id, name: title, color: color)
        } else { registry.createGroup(name: title, color: color, for: editing) }
        self.editing = nil
    }

    static func openTab(beside owner: UUID) {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = UTType.rfMappingReadableTypes
        panel.allowsMultipleSelection = true
        panel.begin { response in
            guard response == .OK else { return }
            let urls = panel.urls
            Task { @MainActor in
                _ = await WindowRouter.shared.openDocuments(urls, beside: owner)
            }
        }
    }
}
