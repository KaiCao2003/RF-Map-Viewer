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

    func testRejectsInvalidAssetNamesAndPrereleaseVersions() {
        XCTAssertFalse(ViewerAddOn(id: "roi", name: "ROI", description: "", version: "1.0.0",
                                   asset: "../roi-1.0.0.zip", sha256: String(repeating: "a", count: 64)).valid)
        XCTAssertFalse(AddOnRepository.isVersion("1.10.2-beta"))
        XCTAssertTrue(ViewerAddOn(id: "new_tool", name: "New utility", description: "", version: "2.0.0",
                                  asset: "new_tool-2.0.0.zip", sha256: String(repeating: "a", count: 64)).valid)
    }
}
