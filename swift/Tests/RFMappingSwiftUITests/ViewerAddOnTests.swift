import CryptoKit
import Foundation
import XCTest
@testable import RFMappingSwiftUI

final class ViewerAddOnTests: XCTestCase {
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
