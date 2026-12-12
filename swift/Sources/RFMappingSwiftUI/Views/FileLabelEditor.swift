import SwiftUI

struct FileLabelDraft: Identifiable {
    let id = UUID()
    let source: RecordingFileVersion
    let indexed: Bool
    let automatic: [String]
    let previous: [String]?
    let saved: [String]

    init(store: RFMappingStore) throws {
        guard let data = store.data, let source = data.sourceVersion else {
            throw RFMappingError.invalidData("Reopen the RF document before editing file labels.")
        }
        self.source = source
        indexed = data.isIndexed
        automatic = RFFileLabels.automatic(data: data, geometry: store.probeGeometry, waveform: store.waveformArtifact)
        previous = try RFFileLabels.embedded(in: data)
        saved = previous ?? store.legacyFileLabels
    }
}

struct FileLabelEditor: View {
    private(set) static var activeSaveCount = 0
    let draft: FileLabelDraft
    let registry: DocumentSyncRegistry
    @Environment(\.dismiss) private var dismiss
    @FocusState private var focused: Bool
    @State private var text: String
    @State private var confirm = false
    @State private var saving = false
    @State private var failure: String?

    init(draft: FileLabelDraft, registry: DocumentSyncRegistry) {
        self.draft = draft
        self.registry = registry
        _text = State(initialValue: draft.saved.joined(separator: "\n"))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 4) {
                Text("File Labels").font(.title2.weight(.semibold))
                Text(draft.source.url.lastPathComponent).font(.headline).lineLimit(2).truncationMode(.middle)
                Text(draft.source.url.deletingLastPathComponent().path).font(.callout)
                    .foregroundStyle(.secondary).lineLimit(2).truncationMode(.head).textSelection(.enabled)
            }
            if !draft.automatic.isEmpty {
                Text(draft.automatic.joined(separator: " · ")).font(.callout)
            }
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("Custom labels").font(.headline)
                    Spacer()
                    Text("One per line").foregroundStyle(.secondary)
                }
                TextEditor(text: $text).font(.body).focused($focused)
                    .accessibilityLabel("Custom labels, one per line")
                    .padding(5).background(.background, in: RoundedRectangle(cornerRadius: 6))
                    .overlay(RoundedRectangle(cornerRadius: 6).stroke(.separator))
                    .frame(minHeight: 115)
            }
            HStack {
                if saving {
                    ProgressView().controlSize(.small)
                    Text("Saving RF file…")
                }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Save…") {
                    let labels = RFFileLabels.normalized(text)
                    if labels == draft.saved && (draft.previous != nil || labels.isEmpty) { dismiss() }
                    else { confirm = true }
                }
                .keyboardShortcut("s", modifiers: .command)
                .buttonStyle(.borderedProminent)
            }
        }
        .disabled(saving)
        .padding(22).frame(width: 460, height: 385)
        .interactiveDismissDisabled(saving)
        .onAppear { focused = true }
        .alert("Save labels inside “\(draft.source.url.lastPathComponent)”?", isPresented: $confirm) {
            Button("Cancel", role: .cancel) {}
            Button("Save Labels", role: .destructive) { save() }
        } message: {
            Text("Back up the RF file before saving. Removing File Labels leaves the changes in place. Without a backup, recovering the original requires rerunning the analysis. Older viewers may ignore these labels or be unable to open the updated file.")
        }
        .alert("Couldn’t save file labels", isPresented: Binding(
            get: { failure != nil }, set: { if !$0 { failure = nil } }
        )) { Button("OK") { failure = nil } } message: { Text(failure ?? "") }
    }

    private func save() {
        Self.activeSaveCount += 1
        saving = true
        let labels = RFFileLabels.normalized(text)
        let snapshot = draft
        Task {
            defer {
                Self.activeSaveCount -= 1
                saving = false
            }
            do {
                try await Task.detached(priority: .userInitiated) {
                    try snapshot.source.saveLabels(indexed: snapshot.indexed, previous: snapshot.previous, labels: labels)
                }.value
                registry.reloadFileLabels(for: snapshot.source.url)
                dismiss()
            } catch { failure = error.localizedDescription }
        }
    }
}
