import CryptoKit
import Foundation
import XCTest
@testable import RFMappingSwiftUI

final class ViewerAddOnTests: XCTestCase {
    func testOnlyUnambiguousSupportedShortcutsBecomeCommands() {
        func command(_ id: String, _ shortcut: String, api: Int = 7) -> ViewerAddOn {
            ViewerAddOn(id: id, name: id, description: "", version: "1.0.1", asset: "\(id)-1.0.1.zip",
                        sha256: String(repeating: "a", count: 64), api_version: api, shortcut: shortcut)
        }
        let items = [command("fast_switch", "Primary+J"), command("first", "Primary+K"),
                     command("duplicate", "Primary+K"), command("reserved", "Primary+O"),
                     command("legacy", "Primary+J", api: 3), command("future", "Primary+J", api: 8),
                     command("typo", "Primary+kj"), command("third", "Primary+B")]
        XCTAssertEqual(ViewerAddOn.shortcuts(for: items), ["fast_switch": "j", "third": "b"])
    }

    func testAPI7CatalogFallbackAndOfficialReceiptContinuity() async throws {
        let entry: [String: Any] = [
            "id": "advanced_output", "name": "Advanced Output", "description": "", "version": "1.1.0",
            "sha256": String(repeating: "a", count: 64), "api_version": 7, "contributes": ["output_workspace"],
            "asset": "advanced_output-1.1.0.zip",
        ]
        let bytes = try JSONSerialization.data(withJSONObject: ["schema": 3, "addons": [entry]])
        var requests: [String] = []
        let (tag, items) = try await AddOnRepository.desktopCatalog(fetch: { url in
            requests.append(url.lastPathComponent)
            if url == AddOnRepository.officialSource { throw URLError(.timedOut) }
            return bytes
        }, github: {
            requests.append("github")
            throw URLError(.cannotConnectToHost)
        })
        XCTAssertNil(tag)
        XCTAssertEqual(requests, ["addons-api7.json", "github", "addon_list.json"])
        var item = try XCTUnwrap(items.first)
        XCTAssertTrue(item.isOutputProvider)
        XCTAssertEqual(item.minimumRuntime, "1.12.8")
        for url in AddOnRepository.officialURLs {
            item.source_url = url.absoluteString
            XCTAssertEqual(item.origin, "")
        }
        do {
            _ = try await AddOnRepository.desktopCatalog(fetch: { _ in Data("{}".utf8) }, github: {
                XCTFail("A malformed catalog is not a network failure")
                return ("", [])
            })
            XCTFail("Malformed catalog accepted")
        } catch is DecodingError {}
    }

    func testPublishedCatalogPrefersAPI7AndWaitsForUpload() throws {
        func index(_ state: String) throws -> String? {
            let payload: [String: Any] = [
                "draft": false, "prerelease": false, "tag_name": "addons-v1.6.1",
                "assets": [["name": "addons-v3.json", "size": 123, "state": "uploaded"],
                           ["name": "addons-api7.json", "size": 456, "state": state]],
            ]
            let release = try JSONDecoder().decode(AddOnRepository.Release.self, from: JSONSerialization.data(withJSONObject: payload))
            return AddOnRepository.catalogIndex(in: release)?.name
        }
        XCTAssertNil(try index("starter"))
        XCTAssertEqual(try index("uploaded"), "addons-api7.json")
        for id in ["window_sync", "advanced_output"] {
            let obsolete = ViewerAddOn(id: id, name: id, description: "", version: "1.0.0",
                                       asset: "\(id)-1.0.0.zip", sha256: String(repeating: "a", count: 64))
            XCTAssertFalse(obsolete.compatible)
        }
    }

    func testEmptyInstallationAndFailedUpdatePreservePreviousVersion() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let files = AddOnFiles(root: root)
        let bytes = Data("fixture".utf8)
        let sha = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        func item(_ version: String) -> ViewerAddOn {
            ViewerAddOn(id: "roi", name: "Annotate ROI", description: "", version: version,
                        asset: "roi-\(version).zip", sha256: sha)
        }
        XCTAssertTrue(files.installed().isEmpty)
        try files.install(item("1.0.0"), zip: bytes)
        XCTAssertEqual(files.installed()["roi"], item("1.0.0"))
        XCTAssertThrowsError(try files.install(item("1.1.0"), zip: Data()))
        XCTAssertEqual(files.installed()["roi"], item("1.0.0"))
        try files.install(item("1.1.0"), zip: bytes)
        XCTAssertEqual(files.installed()["roi"], item("1.1.0"))
    }

    func testCommandLineInstallReadsOnlyVerifiedCatalogSiblings() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let files = AddOnFiles(root: root.appendingPathComponent("profile"))
        let catalog = root.appendingPathComponent("addons-api7.json")
        let bytes = Data("fixture".utf8)
        let command = ViewerAddOn(id: "custom", name: "Custom", description: "", version: "1.0.0",
                                  asset: "custom-1.0.0.zip", sha256: hashHex(SHA256.hash(data: bytes)), api_version: 7,
                                  download_url: "https://example.invalid/other.zip")
        let entry = try JSONSerialization.jsonObject(with: JSONEncoder().encode(command))
        try JSONSerialization.data(withJSONObject: ["schema": 3, "addons": [entry]]).write(to: catalog)
        XCTAssertEqual(try ViewerCommand.parse(["--install-addon", catalog.path, command.id]), .install(catalog, command.id))
        let zip = root.appendingPathComponent(command.asset)
        try Data().write(to: zip)
        XCTAssertThrowsError(try files.installLocal(catalog: catalog, id: command.id))
        XCTAssertTrue(files.installed().isEmpty)
        try bytes.write(to: zip)
        let item = try files.installLocal(catalog: catalog, id: command.id)
        XCTAssertNil(item.download_url)
        XCTAssertEqual(item.source_url, catalog.absoluteString)
        XCTAssertEqual(files.installed()[command.id], item)
        XCTAssertThrowsError(try files.installLocal(catalog: catalog, id: "other"))
        try JSONSerialization.data(withJSONObject: ["schema": 3, "addons": [entry, entry]]).write(to: catalog)
        XCTAssertThrowsError(try files.installLocal(catalog: catalog, id: command.id))
    }

    func testDiscoveryUsesScopedRefsAndSkipsUnpublishedOrIncompatibleReleases() async throws {
        let tags = ["1.9.0", "1.10.0", "1.11.0-rc1", "1.12.0", "1.13.0", "1.14.0", "1.15.0", "1.16.0"]
        var requested: [String] = []
        let chosen = try await AddOnRepository.latest(prefix: "addons-v", fetch: { url in
            let path = url.path
            requested.append(url.lastPathComponent)
            let payload: Any
            var status = 200
            if path.hasSuffix("/git/matching-refs/tags/addons-v") {
                payload = tags.map { ["ref": "refs/tags/addons-v" + $0] } + [["ref": "refs/tags/python-v9.0.0"]]
            } else {
                XCTAssertTrue(path.contains("/releases/tags/addons-v"))
                let tag = url.lastPathComponent
                status = tag == "addons-v1.16.0" ? 404 : 200
                payload = ["tag_name": tag == "addons-v1.13.0" ? "python-v1.13.0" : tag,
                           "draft": tag == "addons-v1.15.0", "prerelease": tag == "addons-v1.14.0",
                           "assets": tag == "addons-v1.12.0" ? [] : [["name": "addons.json", "size": 100]]]
            }
            let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: nil, headerFields: nil)!
            return (try JSONSerialization.data(withJSONObject: payload), response)
        }) { release, _ in release.assets.contains { $0.name == "addons.json" } }
        XCTAssertEqual(chosen.tag_name, "addons-v1.10.0")
        XCTAssertEqual(requested, ["addons-v", "addons-v1.16.0", "addons-v1.15.0", "addons-v1.14.0",
                                   "addons-v1.13.0", "addons-v1.12.0", "addons-v1.10.0"])
    }

    func testDiscoveryPropagatesGitHubRateLimit() async {
        do {
            _ = try await AddOnRepository.latest(prefix: "addons-v", fetch: { url in
                let isRefs = url.path.contains("/matching-refs/")
                let body = Data(#"[{"ref":"refs/tags/addons-v1.0.2"}]"#.utf8)
                let response = HTTPURLResponse(url: url, statusCode: isRefs ? 200 : 403, httpVersion: nil, headerFields: nil)!
                return (body, response)
            }) { _, _ in true }
            XCTFail("Expected the GitHub rate limit to be reported")
        } catch {
            XCTAssertTrue(error.localizedDescription.contains("403"))
        }
    }

    func testRejectsInvalidAssetNamesAndPrereleaseVersions() {
        XCTAssertFalse(ViewerAddOn(id: "roi", name: "ROI", description: "", version: "1.0.0",
                                   asset: "../roi-1.0.0.zip", sha256: String(repeating: "a", count: 64)).valid)
        XCTAssertFalse(AddOnRepository.isVersion("1.10.2-beta"))
        XCTAssertTrue(ViewerAddOn(id: "new_tool", name: "New utility", description: "", version: "2.0.0",
                                  asset: "new_tool-2.0.0.zip", sha256: String(repeating: "a", count: 64)).valid)
    }
}
