import SwiftUI
import UniformTypeIdentifiers

struct AddOnsView: View {
    @ObservedObject private var manager = ViewerAddOns.shared
    @State private var installedOnly = false
    @State private var addingSource = false
    @State private var sourceText = ""
    @State private var sourceError: String?
    @State private var choosingCatalog = false
    @State private var confirming: ViewerAddOn?
    @State private var removing: ViewerAddOn?

    private var items: [ViewerAddOn] {
        if installedOnly { return manager.installed.values.sorted(by: byName) }
        let origin = manager.source == AddOnRepository.officialSource ? "" : manager.source.absoluteString
        let listed = Set(manager.catalog.map(\.id))
        return (manager.catalog + manager.installed.values.filter { $0.origin == origin && !listed.contains($0.id) })
            .sorted(by: byName)
    }

    private func byName(_ a: ViewerAddOn, _ b: ViewerAddOn) -> Bool {
        a.name.localizedStandardCompare(b.name) == .orderedAscending
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Add-ons").font(.title2.weight(.semibold))
                Spacer()
                Menu("Sources") {
                    Button("Official Catalog") { choose(AddOnRepository.officialSource) }
                    Button("Installed Add-ons") { installedOnly = true; manager.reloadInstalled() }
                    ForEach(manager.sources, id: \.self) { url in Button(url.absoluteString) { choose(url) } }
                    Divider()
                    Button("Add Source…") { sourceText = ""; sourceError = nil; addingSource = true }
                    Button("Open Local Catalog…") { choosingCatalog = true }
                    if manager.sources.contains(manager.source) {
                        Button("Remove This Source") { Task { await manager.removeSource() } }
                    }
                    Divider()
                    Link("Add-on Developer Guide", destination: AddOnRepository.developerGuide)
                }.disabled(manager.busy != nil)
                Button("Refresh") {
                    if installedOnly { manager.reloadInstalled() } else { Task { await manager.refresh() } }
                }.disabled(manager.busy != nil)
            }
            Text(installedOnly ? "Installed Add-ons" : manager.source.absoluteString)
                .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(items) { item in
                        Divider()
                        HStack {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(item.name).font(.headline)
                                Text(item.description).foregroundStyle(.secondary)
                                if let current = manager.installed[item.id] {
                                    Text(current.origin == item.origin ? "Installed \(current.version)" : "Installed from another source")
                                        .font(.caption)
                                }
                                if !item.compatible {
                                    Text(item.requiresUpdate ? "Update this add-on to use it." : "Requires a newer viewer").font(.caption)
                                }
                            }
                            Spacer()
                            if let current = manager.installed[item.id] {
                                if current.origin == item.origin {
                                    if !installedOnly && item.compatible && current.version.compare(item.version, options: .numeric) == .orderedAscending {
                                        Button("Update to \(item.version)") { requestInstall(item) }
                                    }
                                    if current.capabilities.contains("output_workspace") {
                                        Button(current.output_enabled == false ? "Enable Output" : "Disable Output") {
                                            manager.setOutputEnabled(current.output_enabled == false, for: current)
                                        }
                                    }
                                    Button("Remove…") { removing = current }
                                }
                            } else {
                                Button("Install") { requestInstall(item) }.disabled(!item.compatible)
                            }
                        }
                    }
                    if items.isEmpty, manager.busy == nil { Text("No add-ons.").foregroundStyle(.secondary) }
                }
            }
            .disabled(manager.busy != nil)
            if let status = manager.busy { HStack { ProgressView().controlSize(.small); Text(status) } }
            if let message = manager.message { Text(message).foregroundStyle(.secondary).textSelection(.enabled) }
        }
        .padding(18)
        .frame(minWidth: 570, idealWidth: 610, minHeight: 330, idealHeight: 420)
        .sheet(isPresented: $addingSource) {
            VStack(alignment: .leading, spacing: 12) {
                Text("Add a catalog source").font(.headline)
                TextField("Catalog JSON URL", text: $sourceText)
                if let sourceError { Text(sourceError).foregroundStyle(.secondary) }
                HStack {
                    Spacer()
                    Button("Cancel") { addingSource = false }.keyboardShortcut(.cancelAction)
                    Button("Add") {
                        do {
                            let url = try AddOnRepository.sourceURL(sourceText.trimmingCharacters(in: .whitespacesAndNewlines))
                            addingSource = false
                            choose(url, subscribe: true)
                        } catch { sourceError = error.localizedDescription }
                    }.keyboardShortcut(.defaultAction)
                }
            }.padding(18).frame(width: 430)
        }
        .fileImporter(isPresented: $choosingCatalog, allowedContentTypes: [.json]) { result in
            if case let .success(url) = result { choose(url) }
        }
        .alert("Install \(confirming?.name ?? "add-on")?", isPresented: Binding(
            get: { confirming != nil }, set: { if !$0 { confirming = nil } }
        ), presenting: confirming) { item in
            Button("Install") { Task { await manager.install(item) } }
            Button("Cancel", role: .cancel) {}
        } message: { item in Text(item.installationWarning ?? "") }
        .alert("Remove \(removing?.name ?? "add-on")?", isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }
        ), presenting: removing) { item in
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) { manager.remove(item) }
        } message: { _ in Text("You can install this add-on again later.") }
        .task { await manager.refresh() }
    }

    private func choose(_ url: URL, subscribe: Bool = false) {
        installedOnly = false
        Task { await manager.selectSource(url, subscribe: subscribe) }
    }

    private func requestInstall(_ item: ViewerAddOn) {
        if item.installationWarning != nil { confirming = item }
        else { Task { await manager.install(item) } }
    }
}
