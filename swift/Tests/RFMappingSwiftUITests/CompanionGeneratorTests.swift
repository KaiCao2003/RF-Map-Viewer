import Foundation
import XCTest
@testable import RFMappingSwiftUI

final class CompanionGeneratorTests: XCTestCase {
    private func fixture(positions: Bool = true, waveforms: Bool = true, goodOnly: Bool = true,
                         single: Bool = false, channelCount: Int = 4) throws -> CompanionGenerator {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let sorting = root.appendingPathComponent("sorting")
        try FileManager.default.createDirectory(at: sorting, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        func write<T>(_ name: String, _ dtype: String, _ values: [T], _ shape: [Int]) throws {
            try npy(dtype: dtype, shape: shape, bytes: values.withUnsafeBytes { Data($0) })
                .write(to: sorting.appendingPathComponent(name + ".npy"))
        }
        try write("channel_map", "<i8", [2, 0], [2])
        try write("channel_positions", "<i8", [100, 40, 0, 20], [2, 2])
        if !single { try write("channel_shanks", "<f4", [Float(1), Float(0)], [2]) }
        try write("spike_clusters", "<i8", [17, 4, 17, 17, 17], [5, 1])
        if waveforms { try write("spike_times", "<i8", [20, 30, 40, 60, 0], [5]) }
        if positions { try write("spike_positions", "<i8", [100, 40, 0, 20, 101, 42, 0, 20, 102, 38], [5, 2]) }
        try Data("cluster_id\tgroup\n17\tgood\n4\tnoise\n".utf8).write(to: sorting.appendingPathComponent("cluster_group.tsv"))
        let binary = root.appendingPathComponent("raw.dat")
        if waveforms {
            var raw = [Int16](repeating: 0, count: 400)
            for i in [20, 40, 60] { raw[i * 4 + 2] = -80 }
            try raw.withUnsafeBytes { Data($0) }.write(to: binary)
        }
        return CompanionGenerator(source: sorting, destination: root, probe: "ProbeB", positions: positions,
                                  goodOnly: goodOnly, singleShank: single,
                                  recording: waveforms ? .init(file: binary, channelCount: channelCount,
                                                               sampleRate: 10_000, gain: 0.25) : nil)
    }

    func testGeneratorMatchesPythonProbeAndV4WaveformFixture() throws {
        let generator = try fixture()
        let urls = try generator.generate()
        let paths = ProbeGeometryPaths(probeName: "ProbeB", positionsURL: urls[0].appendingPathComponent("positions.probe"),
                                       channelsURL: urls[0].appendingPathComponent("channels.csv"))
        let geometry = try ProbeGeometryDiscovery.load(paths)
        XCTAssertEqual(geometry.units, [ProbeUnitPosition(unitID: 17, xMicrometers: 101, yMicrometers: 40)])
        let waves = try WaveformArtifactStore(directory: urls[1])
        XCTAssertEqual(waves.channels.map(\.channelID), [2, 0])
        let summary = try waves.summary(for: 17)
        XCTAssertEqual(summary.bestChannelID, 2)
        XCTAssertEqual(summary.totalSpikeCount, 4)
        XCTAssertEqual(summary.selectedSpikeCount, 3)
        XCTAssertEqual(summary.timeCoveragePercent, 40)
        let plot = try waves.payload(for: 17, mode: .sameShank)
        XCTAssertEqual(plot.valuesMicrovolts[plot.bestChannelRow][5], -20)
        XCTAssertEqual(plot.timesMilliseconds[5], 0)
        XCTAssertThrowsError(try generator.generate())
        XCTAssertEqual(try WaveformArtifactStore(directory: urls[1]).summary(for: 17), summary)
    }

    func testIndependentOutputsAndSingleShankConfirmation() throws {
        let probeOnly = try fixture(waveforms: false, goodOnly: false, single: true)
        let url = try XCTUnwrap(probeOnly.generate().first)
        let text = try String(contentsOf: url.appendingPathComponent("positions.probe"), encoding: .utf8)
        XCTAssertEqual(text.split(separator: "\n").map(String.init), ["unit_index,unit_id,x_um,y_um", "0,4,0.0,20.0", "1,17,100.5,39.0"])
        let waveOnly = try fixture(positions: false, goodOnly: false)
        let waves = try WaveformArtifactStore(directory: XCTUnwrap(waveOnly.generate().first))
        XCTAssertEqual(Set(waves.unitSummaries.keys), [4, 17])
        let incomplete = try fixture()
        try FileManager.default.removeItem(at: incomplete.source.appendingPathComponent("channel_shanks.npy"))
        XCTAssertThrowsError(try incomplete.generate())
    }

    func testInvalidChannelCountAndPublicationRaceLeaveNoPartialOutput() throws {
        let invalid = try fixture(channelCount: 2)
        XCTAssertThrowsError(try invalid.generate())
        let generator = try fixture()
        let path = generator.destination.appendingPathComponent("waveform/ProbeB")
        var fixtureError: Error?
        XCTAssertThrowsError(try generator.generate { message in
            guard message.hasPrefix("Unit ") else { return }
            do {
                try FileManager.default.createDirectory(at: path, withIntermediateDirectories: true)
                try Data("other run".utf8).write(to: path.appendingPathComponent("keep"))
            } catch { fixtureError = error }
        })
        XCTAssertNil(fixtureError)
        XCTAssertEqual(try String(contentsOf: path.appendingPathComponent("keep"), encoding: .utf8), "other run")
        XCTAssertFalse(FileManager.default.fileExists(atPath: generator.destination.appendingPathComponent("spike_position/ProbeB").path))
        let files = try FileManager.default.contentsOfDirectory(atPath: generator.destination.path)
        XCTAssertFalse(files.contains(where: { $0.hasPrefix(".rfmap-companions-") }))
    }

    func testCancellationBeforePublicationLeavesNoOutputs() async throws {
        let generator = try fixture()
        let worker = Task.detached {
            try generator.generate { message in
                if message.hasPrefix("Unit ") { withUnsafeCurrentTask { $0?.cancel() } }
            }
        }
        do { _ = try await worker.value; XCTFail("Expected cancellation") } catch is CancellationError {}
        let files = try FileManager.default.contentsOfDirectory(atPath: generator.destination.path)
        XCTAssertEqual(Set(files), ["sorting", "raw.dat"])
    }

    func testSeedZeroMatchesNumpyChoiceAcrossSequentialUnits() {
        // Sorted sample sums generated using the release generator's
        // default_rng(0).choice(n, min(500,n), replace=False) for each n.
        let cases = [(1, 0), (3, 3), (20, 190), (500, 124750), (501, 124859), (5001, 1261432),
                     (10000, 2557401), (10001, 2382922), (22000, 5506890), (25000, 6104804), (45000, 11131981)]
        var rng = WaveformSampleSelection()
        for (count, sum) in cases {
            let selected = rng.choose(from: Array(0..<count))
            XCTAssertEqual(Set(selected).count, min(500, count))
            XCTAssertEqual(selected.reduce(0, +), sum)
            XCTAssertEqual(selected, selected.sorted())
        }
    }
}
