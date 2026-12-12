import Foundation
import XCTest
@testable import RFMappingSwiftUI

final class ADNSelectionTests: XCTestCase {
    private func selectionURL() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        return root.appendingPathComponent("adn_neuron.npy")
    }

    private func numpyFixture(_ version: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(
            forResource: "adn-numpy", withExtension: "json", subdirectory: "Fixtures"
        ))
        let fixtures = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: url))
        return try XCTUnwrap(Data(base64Encoded: XCTUnwrap(fixtures[version])))
    }

    func testConcurrentEditorsMergeDeltasUnderPythonsSiblingLock() throws {
        let url = try selectionURL().deletingLastPathComponent().appendingPathComponent("ROI_unit.npy")
        try ADNSelection.save([10, 22], probeName: "ProbeA", to: url)
        try ADNSelection.save([99], probeName: "ProbeB", to: url)
        let first = try ADNSelection.saveEdits(original: [10, 22], edited: [10, 31], probeName: "ProbeA", to: url)
        XCTAssertEqual(first, [10, 31])
        let second = try ADNSelection.saveEdits(original: [10, 22], edited: [10, 22, 41], probeName: "ProbeA", to: url)
        XCTAssertEqual(second, [10, 31, 41])
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeB"), [99])
        let lock = url.deletingLastPathComponent().appendingPathComponent(".ROI_unit.npy.lock")
        let fd = open(lock.path, O_RDWR)
        XCTAssertGreaterThanOrEqual(fd, 0)
        defer { close(fd) }
        XCTAssertEqual(flock(fd, LOCK_EX | LOCK_NB), 0)
        XCTAssertThrowsError(try ADNSelection.saveEdits(original: second, edited: [], probeName: "ProbeA", to: url)) {
            XCTAssertTrue($0.localizedDescription.contains("Another editor"))
        }
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeA"), second)
    }

    func testSelectionPathUsesNearestRFRecordingSession() {
        let source = URL(fileURLWithPath: "/recordings/m21/261006/261006_3/data/rfmapping/ProbeA/regular.rfmap")
        XCTAssertEqual(
            ADNSelection.selectionURL(forRFURL: source)?.path,
            "/recordings/m21/261006/261006_3/data/ROI_unit.npy"
        )
        XCTAssertNil(ADNSelection.selectionURL(forRFURL: URL(fileURLWithPath: "/exports/regular_261006_3_A.rfmap")))
    }

    func testNamedROISeparatesRegionsAndPreservesLegacyProbes() throws {
        let directory = try selectionURL().deletingLastPathComponent()
        let legacy = directory.appendingPathComponent("adn_neuron.npy")
        let old = try numpyFixture("1")
        try old.write(to: legacy)
        let destination = directory.appendingPathComponent("adn_unit.npy")
        try ADNSelection.save([13], probeName: "ProbeA", to: destination)
        XCTAssertEqual(try ADNSelection.load(from: destination, probeName: "ProbeA"), [13])
        XCTAssertEqual(try ADNSelection.load(from: destination, probeName: "ProbeB"), [42, -7])
        XCTAssertEqual(try Data(contentsOf: legacy), old)
        XCTAssertEqual(try ADNSelection.load(from: directory.appendingPathComponent("AV_unit.npy"), probeName: "ProbeA"), [])
        XCTAssertEqual(try ADNSelection.normalizedName(" AV lateral "), "AV lateral")
        for input in ["../AV", "AV/left", "CON.left", "AV.", ""] {
            XCTAssertThrowsError(try ADNSelection.normalizedName(input))
        }
    }

    func testReadsPythonNumPyFilesAcrossHeaderVersions() throws {
        let url = try selectionURL()
        for version in ["1", "2", "3"] {
            try numpyFixture(version).write(to: url)
            XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeA"), [17, 42, 1_099_511_627_783])
            XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeB"), [42, -7])
        }
        try numpyFixture("empty").write(to: url)
        XCTAssertTrue(try ADNSelection.load(from: url, probeName: "ProbeA").isEmpty)
    }

    func testSavingReplacesOnlyCurrentProbeAndProducesNumPyBytes() throws {
        let url = try selectionURL()
        XCTAssertTrue(try ADNSelection.load(from: url, probeName: "ProbeA").isEmpty)
        let fixture = try numpyFixture("1")
        try fixture.write(to: url)
        try ADNSelection.save([42, 17, 1_099_511_627_783], probeName: "ProbeA", to: url)
        let saved = try Data(contentsOf: url)
        // NumPy's header and row bytes, reordered as other probes then sorted current IDs.
        var expected = fixture.prefix(128)
        for row in [0, 4, 1, 2, 3] {
            expected.append(fixture.subdata(in: (128 + row * 72)..<(128 + (row + 1) * 72)))
        }
        XCTAssertEqual(saved, expected)
        try ADNSelection.save([99], probeName: "ProbeA", to: url)
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeA"), [99])
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeB"), [42, -7])
        try ADNSelection.save([], probeName: "ProbeA", to: url)
        XCTAssertTrue(try ADNSelection.load(from: url, probeName: "ProbeA").isEmpty)
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeB"), [42, -7])
        try ADNSelection.save([], probeName: "ProbeB", to: url)
        XCTAssertEqual(try Data(contentsOf: url), try numpyFixture("empty"))
    }

    func testUTF32ProbeNamesAndNestedOutputDirectory() throws {
        let url = try selectionURL().deletingLastPathComponent().appendingPathComponent("261006_3/data/adn_neuron.npy")
        try ADNSelection.save([17], probeName: "Probe🐭", to: url)
        try ADNSelection.save([42], probeName: "ProbeB", to: url)
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "Probe🐭"), [17])
        XCTAssertEqual(try ADNSelection.load(from: url, probeName: "ProbeB"), [42])
    }

    func testInvalidOrTruncatedSchemaIsRejectedWithoutOverwriting() throws {
        let url = try selectionURL()
        let fixture = try numpyFixture("1")
        var wrongDtype = fixture
        let descriptor = try XCTUnwrap(wrongDtype.range(of: Data("<U16".utf8)))
        wrongDtype.replaceSubrange(descriptor, with: Data("<U15".utf8))
        for invalid in [Data("not numpy".utf8), fixture.prefix(11), fixture.dropLast(), wrongDtype] {
            try invalid.write(to: url)
            XCTAssertThrowsError(try ADNSelection.load(from: url, probeName: "ProbeA"))
            XCTAssertThrowsError(try ADNSelection.save([99], probeName: "ProbeA", to: url))
            XCTAssertEqual(try Data(contentsOf: url), invalid)
        }
    }

    func testFullGeometryIncludesUnitsAbsentFromRFData() throws {
        let positions = try selectionURL().deletingLastPathComponent().appendingPathComponent("positions.probe")
        try Data("unit_index,unit_id,x_um,y_um\n0,17,7.5,120\n1,99,20,130\n2,42,nan,nan\n".utf8).write(to: positions)
        let paths = ProbeGeometryPaths(probeName: "ProbeA", positionsURL: positions, channelsURL: nil)
        XCTAssertEqual(try ProbeGeometryDiscovery.load(paths).units.map(\.unitID), [17, 99, 42])
        XCTAssertEqual(try ProbeGeometryDiscovery.load(paths, rfUnitIDs: [17]).units.map(\.unitID), [17])
        XCTAssertThrowsError(try ProbeGeometryDiscovery.load(paths, rfUnitIDs: []))
    }
}
