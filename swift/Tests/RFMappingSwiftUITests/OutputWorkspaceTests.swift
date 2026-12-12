import CryptoKit
import Foundation
import XCTest
@testable import RFMappingSwiftUI

final class OutputWorkspaceTests: XCTestCase {
    @MainActor
    func testLocalCatalogInstallsIndependentWorkspaceAndDetectsStaleOrCorruptArchives() async throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: folder) }
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let manifest = folder.appendingPathComponent("output.json")
        try Data(#"{"schema":1,"workspace":"figure-studio","first_page":{"name":"Probe review","plots":["probe","hd.polar"],"style":"Slides / poster"}}"#.utf8)
            .write(to: manifest)
        let archive = folder.appendingPathComponent("custom_output-1.0.0.zip")
        _ = try runTool("/usr/bin/zip", ["-jq", archive.path, manifest.path])
        let digest = hashHex(SHA256.hash(data: try Data(contentsOf: archive)))
        let entry = ViewerAddOn(id: "custom_output", name: "Probe review", description: "", version: "1.0.0",
                                asset: archive.lastPathComponent, sha256: digest, api_version: 6,
                                contributes: ["output_workspace"])
        let index = folder.appendingPathComponent("addons-v3.json")
        let json = try JSONSerialization.jsonObject(with: JSONEncoder().encode(entry))
        try JSONSerialization.data(withJSONObject: ["schema": 3, "addons": [json]]).write(to: index)
        let files = AddOnFiles(root: folder.appendingPathComponent("profile"))
        let manager = ViewerAddOns(files: files)
        await manager.selectSource(index)
        let available = try XCTUnwrap(manager.catalog.first)
        XCTAssertEqual(available.origin, index.absoluteString)
        await manager.install(available)
        let installed = try XCTUnwrap(files.installed()[entry.id], manager.message ?? "")
        XCTAssertTrue(manager.installedCommands.isEmpty)
        XCTAssertEqual(try files.outputPage(for: installed), OutputPageRecipe(name: "Probe review", plots: ["probe", "hd.polar"], style: .presentation))
        manager.setOutputEnabled(false, for: installed)
        let disabled = try XCTUnwrap(files.installed()[entry.id])
        XCTAssertFalse(disabled.isOutputProvider)
        XCTAssertThrowsError(try files.outputPage(for: disabled))
        await manager.install(available)
        XCTAssertEqual(files.installed()[entry.id], disabled)
        manager.setOutputEnabled(true, for: disabled)
        let enabled = try XCTUnwrap(files.installed()[entry.id])
        XCTAssertTrue(enabled.isOutputProvider)
        var other = available
        other.source_url = "https://publisher.example/index.json"
        XCTAssertThrowsError(try files.install(other, zip: Data(contentsOf: archive)))
        let installedArchive = files.root.appendingPathComponent(entry.id).appendingPathComponent(entry.asset)
        try Data("invalid".utf8).write(to: installedArchive)
        XCTAssertThrowsError(try files.outputPage(for: enabled))
        manager.remove(enabled)
        XCTAssertTrue(files.installed().isEmpty)
        XCTAssertThrowsError(try files.outputPage(for: enabled))
    }

    func testDocumentLinkedToolsRequireABundleThatUnderstandsNativeSelection() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        for contextSupport in [false, true] {
            let app = root.appendingPathComponent("Viewer-\(contextSupport).app")
            let contents = app.appendingPathComponent("Contents")
            let macOS = contents.appendingPathComponent("MacOS")
            try FileManager.default.createDirectory(at: macOS, withIntermediateDirectories: true)
            let executable = macOS.appendingPathComponent("Viewer")
            try Data().write(to: executable)
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: executable.path)
            var info: [String: Any] = ["CFBundleIdentifier": "org.local.rfmapping.viewer",
                                      "CFBundleShortVersionString": "1.12.7", "CFBundlePackageType": "APPL",
                                      "CFBundleExecutable": "Viewer"]
            if contextSupport { info["RFMappingUtilityContextVersion"] = 1 }
            try PropertyListSerialization.data(fromPropertyList: info, format: .xml, options: 0)
                .write(to: contents.appendingPathComponent("Info.plist"))
            XCTAssertNotNil(ViewerAddOns.runtimeExecutable(at: app, minimumVersion: "1.12.7", requiresContext: false))
            XCTAssertEqual(ViewerAddOns.runtimeExecutable(at: app, minimumVersion: "1.12.7", requiresContext: true) != nil,
                           contextSupport)
        }
    }

    func testSourceSubscriptionsAndModernReceiptCompatibility() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let profile = AddOnProfile(root: root)
        let source = try AddOnRepository.sourceURL("https://publisher.example/desktop/catalog.json#current")
        try profile.subscription(source, add: true)
        try profile.subscription(source, add: true)
        XCTAssertEqual(try profile.sources(), [source])
        let entry: [String: Any] = [
            "id": "tool", "name": "A tool", "description": "", "version": "1.0.0",
            "download_url": "archive.zip", "sha256": String(repeating: "a", count: 64),
            "api_version": 5, "contributes": ["command", "workspace"]
        ]
        let payload = try JSONSerialization.data(withJSONObject: [
            "schema": 3, "download_base_url": "../packages", "addons": [entry]
        ])
        var tool = try XCTUnwrap(AddOnRepository.decodeSource(payload, from: source).first)
        XCTAssertTrue(tool.compatible)
        XCTAssertEqual(tool.download_url, "https://publisher.example/packages/archive.zip")
        XCTAssertEqual(tool.asset, "tool-1.0.0.zip")
        tool.contributes = ["output_workspace"]
        XCTAssertFalse(tool.compatible)
        tool.api_version = 7
        XCTAssertTrue(tool.compatible)
        tool.api_version = 8
        XCTAssertFalse(tool.compatible)
        let duplicates = try JSONSerialization.data(withJSONObject: ["schema": 3, "addons": [entry, entry]])
        XCTAssertThrowsError(try AddOnRepository.decodeSource(duplicates, from: source))
        XCTAssertThrowsError(try AddOnRepository.sourceURL("https://name:secret@publisher.example"))
        try profile.subscription(source, add: false)
        XCTAssertEqual(try profile.sources(), [])
    }
}
