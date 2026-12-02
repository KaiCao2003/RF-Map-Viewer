import SwiftUI

struct AddOnsView: View {
    @ObservedObject private var manager = ViewerAddOns.shared

    private var items: [ViewerAddOn] {
        let listed = Set(manager.catalog.map(\.id))
        return (manager.catalog + manager.installed.values.filter { !listed.contains($0.id) })
            .sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text("Utility Add-ons").font(.title2.weight(.semibold))
                Spacer()
                Button("Check for Updates") { Task { await manager.refresh() } }
                    .disabled(manager.busy != nil)
            }
            ForEach(items) { item in
                Divider()
                HStack {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(item.name).font(.headline)
                        Text(item.description).foregroundStyle(.secondary)
                        if let installed = manager.installed[item.id] {
                            Text("Installed \(installed.version)").font(.caption)
                        }
                    }
                    Spacer()
                    if let installed = manager.installed[item.id] {
                        if installed.version.compare(item.version, options: .numeric) == .orderedAscending {
                            Button("Update to \(item.version)") { Task { await manager.install(item) } }
                        }
                        Button("Remove") { manager.remove(installed) }
                    } else {
                        Button("Install") { Task { await manager.install(item) } }
                    }
                }
                .disabled(manager.busy != nil)
            }
            if let status = manager.busy {
                HStack {
                    ProgressView().controlSize(.small)
                    Text(status)
                }
            }
            if let message = manager.message { Text(message).foregroundStyle(.secondary).textSelection(.enabled) }
        }
        .padding(20)
        .frame(minWidth: 560, minHeight: 200, alignment: .topLeading)
        .task { await manager.refresh() }
    }
}
