import AppKit
import CryptoKit
import SwiftUI

struct OutputPageRecipe: Codable, Hashable {
    let name: String
    let plots: [String]
    var style: FigurePageStyle? = nil

    var isSupported: Bool {
        !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !plots.isEmpty
            && plots.allSatisfy { $0 == "current-view" || FigureExportPlotKind(rawValue: $0) != nil }
    }

    func page(for snapshot: ViewerSyncState) -> FigurePageTemplate {
        FigurePageTemplate(name: name, plots: plots.map { kind in
            let plot = FigureExportPlotKind(rawValue: kind) ?? .currentViewerDefault(from: snapshot)
            return FigurePlotPlacement(kind: plot)
        })
    }
}

private struct OutputWorkspaceManifest: Decodable {
    let schema: Int
    let workspace: String
    let first_page: OutputPageRecipe
}

extension AddOnFiles {
    func outputPage(for item: ViewerAddOn) throws -> OutputPageRecipe {
        guard item.isOutputProvider, installed()[item.id] == item else {
            throw RFMappingError.invalidData("The output add-on changed. Choose Export Figures again.")
        }
        let archive = root.appendingPathComponent(item.id).appendingPathComponent(item.asset)
        let bytes = try Data(contentsOf: archive, options: .mappedIfSafe)
        guard hashHex(SHA256.hash(data: bytes)) == item.sha256 else {
            throw RFMappingError.invalidData("The installed output package failed checksum verification.")
        }
        // Read the verified bytes, so a simultaneous update cannot replace the manifest being selected.
        let stage = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try bytes.write(to: stage, options: .atomic)
        defer { try? FileManager.default.removeItem(at: stage) }
        let json = try runTool("/usr/bin/unzip", ["-p", stage.path, "output.json"], maximumBytes: 65_536)
        let manifest = try JSONDecoder().decode(OutputWorkspaceManifest.self, from: json)
        let page = manifest.first_page
        guard manifest.schema == 1, manifest.workspace == "figure-studio", page.isSupported else {
            throw RFMappingError.invalidData("This output workspace requires an unsupported native figure recipe.")
        }
        return page
    }
}

@MainActor
extension ViewerAddOns {
    func openOutput(from store: RFMappingStore, openWindow: OpenWindowAction) {
        guard store.canExport else {
            store.errorMessage = "Wait for the recording to finish loading before opening Figure Studio."
            return
        }
        reloadInstalled()
        let providers = installed.values.filter(\.isOutputProvider).sorted { $0.name < $1.name }
        guard !providers.isEmpty else {
            let alert = NSAlert()
            alert.messageText = "Export Figures"
            alert.informativeText = "Enable or install an output workspace in Add-ons, such as Advanced Output."
            alert.addButton(withTitle: "Open Add-ons")
            alert.addButton(withTitle: "Cancel")
            if alert.runModal() == .alertFirstButtonReturn { openWindow(id: "utility-addons") }
            return
        }
        let provider: ViewerAddOn
        if providers.count == 1 {
            provider = providers[0]
        } else {
            let alert = NSAlert()
            alert.messageText = "Choose an output workspace"
            let choices = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 260, height: 26), pullsDown: false)
            choices.addItems(withTitles: providers.map(\.name))
            alert.accessoryView = choices
            alert.addButton(withTitle: "Open")
            alert.addButton(withTitle: "Cancel")
            guard alert.runModal() == .alertFirstButtonReturn else { return }
            provider = providers[choices.indexOfSelectedItem]
        }
        do {
            let page = try files.outputPage(for: provider)
            guard let request = FigureExportWindowRegistry.shared.prepare(from: store, firstPage: page) else {
                store.errorMessage = store.isUnitCacheComplete
                    ? "No units pass the current filters. Change the filters before opening Figure Export."
                    : "Load an RF dataset and wait for all units to cache before opening Figure Export."
                return
            }
            openWindow(value: request)
        } catch { store.errorMessage = error.localizedDescription }
    }
}
