import CryptoKit
import XCTest
@testable import RFMappingSwiftUI

final class LegacyFileLabelsTests: XCTestCase {
    func testReadsOnlyTheLegacyLabelsForTheCurrentRFPath() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: directory) }
        let first = directory.appendingPathComponent("first.rfmap")
        let second = directory.appendingPathComponent("second.rfmap")
        let canonical = first.standardizedFileURL.resolvingSymlinksInPath().path
        let filename = hashHex(SHA256.hash(data: Data(canonical.utf8))) + ".json"
        try JSONEncoder().encode(["Reviewed"]).write(to: directory.appendingPathComponent(filename))
        XCTAssertEqual(try RFFileLabels.legacyLabels(for: first, directory: directory), ["Reviewed"])
        XCTAssertEqual(try RFFileLabels.legacyLabels(for: second, directory: directory), [])
    }
}
