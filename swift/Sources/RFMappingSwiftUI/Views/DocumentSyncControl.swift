import SwiftUI

struct DocumentSyncControl: View {
    let registry: DocumentSyncRegistry
    let windowID: UUID

    var body: some View {
        if registry.groupControlsEnabled {
            Button { registry.requestPicker(for: windowID) } label: {
                if let group = registry.tabs.group(for: windowID) {
                    Label("Sync · \(group.name)…", systemImage: "link.circle.fill")
                } else {
                    Label("Sync…", systemImage: "link")
                }
            }
            .disabled(registry.candidates(for: windowID).isEmpty)
            .help("Choose the document windows in this sync group")
        } else {
            Button { registry.toggleAll(from: windowID) } label: {
                Label(registry.isSyncingAll ? "Stop syncing all" : "Sync all windows",
                      systemImage: registry.isSyncingAll ? "link.circle.fill" : "link")
            }
            .disabled(registry.candidates(for: windowID).isEmpty)
            .help(registry.isSyncingAll ? "Stop syncing all document windows" : "Sync all open document windows, including later arrivals")
        }
    }
}

struct DocumentSyncSheet: View {
    let registry: DocumentSyncRegistry
    let windowID: UUID
    @ObservedObject private var addOns = ViewerAddOns.shared
    @Environment(\.dismiss) private var dismiss
    @State private var selection: Set<UUID>

    init(registry: DocumentSyncRegistry, windowID: UUID) {
        self.registry = registry
        self.windowID = windowID
        _selection = State(initialValue: registry.partners(for: windowID))
    }

    var body: some View {
        let candidates = registry.candidates(for: windowID)
        VStack(alignment: .leading, spacing: 14) {
            Text("Sync with other windows").font(.title2.weight(.semibold))
            if candidates.isEmpty {
                Text("Open another RF map in the File menu to synchronize its viewer with this one.")
                    .foregroundStyle(.secondary)
            } else {
                Text("Select documents to share controls. Use ⌘-click for individual rows or Shift-click for a range.")
                    .foregroundStyle(.secondary)
                List(candidates, selection: $selection) { document in
                    Toggle(isOn: binding(for: document.id)) {
                        HStack {
                            VStack(alignment: .leading) {
                                Text(document.name).lineLimit(1).truncationMode(.middle)
                                Text(document.path).font(.caption).foregroundStyle(.secondary)
                                    .lineLimit(1).truncationMode(.middle)
                                if addOns.isEnabled("file_labels") {
                                    let labels = registry.fileLabels(for: document.id)
                                    if !labels.isEmpty { Text(labels.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary) }
                                }
                            }
                            Spacer()
                            if let group = registry.tabs.group(for: document.id) {
                                Text(group.name).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    .toggleStyle(.checkbox)
                    .help(document.path)
                    .tag(document.id)
                }
                .listStyle(.bordered)
                .frame(height: min(300, CGFloat(candidates.count * 60 + 12)))
            }
            HStack {
                if registry.groupNumber(for: windowID) != nil {
                    Button("Leave Group") {
                        registry.leave(windowID)
                        dismiss()
                    }
                }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Apply") {
                    registry.setPartners(selection, for: windowID)
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
                .disabled(selection == registry.partners(for: windowID))
            }
        }
        .padding(20)
        .frame(width: 520)
    }

    private func binding(for id: UUID) -> Binding<Bool> {
        Binding(
            get: { selection.contains(id) },
            set: { included in
                if included { selection.insert(id) } else { selection.remove(id) }
            }
        )
    }
}
