import AppKit
import XCTest
@testable import RFMappingSwiftUI

final class AutocorrelogramTests: XCTestCase {
    private func writeVector(_ values: [Int32], to url: URL, shape: [Int]? = nil, dtype: String = "<i4") throws {
        try npy(dtype: dtype, shape: shape ?? [values.count, 1], bytes: values.withUnsafeBytes { Data($0) }).write(to: url)
    }

    private func fixture(samples: [Int32] = [200, 0, 40, 100, 1600], ids: [Int32] = [17, 17, 99, 17, 17]) throws -> ACGSource {
        let temp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        let root = temp.appendingPathComponent("261201_2", isDirectory: true)
        let session = root.appendingPathComponent("261201", isDirectory: true)
        let sorting = root.appendingPathComponent("kilosort/ProbeA/kilosort_2", isDirectory: true)
        let recording = session.appendingPathComponent("Record Node 101/experiment1/recording1")
        let stream = recording.appendingPathComponent("continuous/OneBox-110.ProbeA")
        try FileManager.default.createDirectory(at: stream, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: temp) }
        try FileManager.default.createDirectory(at: sorting, withIntermediateDirectories: true)
        let json = """
        {"continuous":[
          {"stream_name":"ProbeA","folder_name":"OneBox-110.ProbeA/","sample_rate":20000,"num_channels":2},
          {"stream_name":"OneBox-ADC","folder_name":"ADC","sample_rate":30300.5},
          {"stream_name":"ProbeA-LFP","folder_name":"LFP","sample_rate":2500},
          {"stream_name":"ProbeB","folder_name":"OneBox-110.ProbeB/","sample_rate":30000}
        ]}
        """
        try Data(json.utf8).write(to: recording.appendingPathComponent("structure.oebin"))
        try writeVector([Int32](repeating: 762_000, count: 10_000), to: stream.appendingPathComponent("sample_numbers.npy"))
        try writeVector(samples, to: sorting.appendingPathComponent("spike_times.npy"))
        try writeVector(ids, to: sorting.appendingPathComponent("spike_clusters.npy"), shape: [ids.count])
        return ACGSource(session: session, sorting: sorting)
    }

    func testInferenceOnlyUsesUnambiguousRecordingAndCorrectProbe() throws {
        let source = try fixture()
        let root = source.session.deletingLastPathComponent()
        let rf = root.appendingPathComponent("data/rfmapping/ProbeA/regular/regular.rfmap")
        XCTAssertTrue(ACGSource.descriptors(in: root).isEmpty)
        XCTAssertEqual(ACGSource.infer(rfURL: rf, probeName: "ProbeA"), source)
        XCTAssertNil(ACGSource.infer(rfURL: rf, probeName: "B"))
        let recording = try XCTUnwrap(ACGSource.descriptors(in: source.session).first).deletingLastPathComponent()
        let experiment = recording.deletingLastPathComponent()
        for folder in [recording, experiment, experiment.deletingLastPathComponent()] {
            XCTAssertEqual(ACGSource.descriptors(in: folder).count, 1)
        }
        try FileManager.default.copyItem(at: recording, to: experiment.appendingPathComponent("recording2"))
        XCTAssertNil(ACGSource.infer(rfURL: rf, probeName: "A"))
        XCTAssertThrowsError(try source.spikes(unitID: 17))
        let params = #"dat_path = 'C:/backup/Record Node 101/experiment1/recording2/continuous/OneBox-110.ProbeA/continuous.dat'"#
        try Data(params.utf8).write(to: source.sorting.appendingPathComponent("params.py"))
        XCTAssertEqual(try source.spikes(unitID: 17).sampleRate, 20_000)
    }

    func testStandalonePickerReadsAllChunksWithoutAccessingSamples() throws {
        let source = try fixture()
        try FileManager.default.removeItem(at: source.sorting.appendingPathComponent("spike_times.npy"))
        var ids = [Int32](repeating: 0, count: 1_000_003)
        ids[0] = 31
        ids[1_000_001] = 4
        ids[1_000_002] = 31
        try writeVector(ids, to: source.sorting.appendingPathComponent("spike_clusters.npy"))
        XCTAssertEqual(try source.availableUnits(), [0, 4, 31])
    }

    func testRawSampleClockAndRatesAgreeWithPython() throws {
        let source = try fixture()
        let params = source.sorting.appendingPathComponent("params.py")
        for hz in [nil, "2e4 # neural", "20_000"] {
            if let hz { try Data("sample_rate = \(hz)\n".utf8).write(to: params) }
            let spikes = try source.spikes(unitID: 17)
            XCTAssertEqual(spikes.sortedSamples, [0, 100, 200, 1600])
            let result = try spikes.histogram(binMS: 1, windowMS: 12)
            var expected = [Double](repeating: 0, count: 25)
            for i in [7, 17] { expected[i] = 500 }
            for i in [2, 22] { expected[i] = 250 }
            XCTAssertEqual(result.rates, expected)
        }
        XCTAssertTrue(try source.spikes(unitID: 99).histogram(binMS: 1, windowMS: 50).rates.allSatisfy { $0 == 0 })
        XCTAssertThrowsError(try source.spikes(unitID: 42))
    }

    func testCentralPairsBoundaryTiesAndNonintegralWindows() throws {
        let coincident = try fixture(samples: [2000, 2000, 2004], ids: [17, 17, 17]).spikes(unitID: 17)
        XCTAssertEqual(try coincident.histogram(binMS: 1, windowMS: 1).rates, [0, 2000, 0])
        let edges = try fixture(samples: [0, 2500, 7500], ids: [17, 17, 17]).spikes(unitID: 17)
        XCTAssertEqual(try edges.histogram(binMS: 250, windowMS: 250).rates, [2 / 0.75, 0, 2 / 0.75])
        XCTAssertEqual(try edges.histogram(binMS: 2, windowMS: 25).rates.count, 25)
        XCTAssertEqual(try edges.histogram(binMS: 2, windowMS: 0.5).rates, [0])
        for value in [0, -1, Double.infinity, .nan] {
            XCTAssertThrowsError(try edges.histogram(binMS: value, windowMS: 1))
            XCTAssertThrowsError(try edges.histogram(binMS: 1, windowMS: value))
        }
    }

    func testMatchingRateAndLiteralParametersOnly() throws {
        let source = try fixture()
        let marker = source.sorting.appendingPathComponent("executed")
        let params = source.sorting.appendingPathComponent("params.py")
        for statement in ["sample_rate = 30300.5", "sample_rate = open('\(marker.path)', 'w')",
                          "sample_rate = True", "dat_path = 'old/continuous/other/continuous.dat'"] {
            try Data(statement.utf8).write(to: params)
            XCTAssertThrowsError(try source.spikes(unitID: 17))
            XCTAssertFalse(FileManager.default.fileExists(atPath: marker.path))
        }
        // A published split may retain the original list of files.
        try Data("dat_path = ['one.bin',\n 'two.bin']".utf8).write(to: params)
        XCTAssertEqual(try source.spikes(unitID: 17).sampleRate, 20_000)
        let external = source.session.deletingLastPathComponent().appendingPathComponent("other", isDirectory: true)
        try FileManager.default.copyItem(at: source.sorting, to: external)
        XCTAssertThrowsError(try ACGSource(session: source.session, sorting: external).spikes(unitID: 17))
    }

    @MainActor
    func testStandaloneUnitsAndChangingSessionInvalidatesSourceAndPlot() async throws {
        let source = try fixture()
        let model = AutocorrelogramModel(store: nil)
        model.chooseSession(source.session)
        let folder = await model.resolveSource()
        XCTAssertEqual(folder, source.session)
        model.chooseSorting(source.sorting, for: source.session)
        _ = await model.resolveSource()
        XCTAssertEqual(model.unitIDs, [17, 99])
        XCTAssertEqual(model.selectedUnit, 17)
        await model.refresh()
        XCTAssertEqual(model.currentPlot?.unitID, 17)
        XCTAssertFalse(model.recordingInputs.isEmpty)
        model.stepUnit(-1)
        XCTAssertNil(model.currentPlot)
        await model.refresh()
        XCTAssertEqual(model.currentPlot?.unitID, 99)
        model.binMS = 0.25
        XCTAssertNil(model.currentPlot)
        await model.refresh()
        XCTAssertEqual(model.currentPlot?.rates.count, 401)
        model.chooseSession(source.session.deletingLastPathComponent())
        XCTAssertNil(model.sorting)
        XCTAssertNil(model.currentPlot)
        XCTAssertNil(model.selectedUnit)
        let invalid = await model.resolveSource()
        XCTAssertNil(invalid)
        XCTAssertNotNil(model.sourceError)
        model.chooseSorting(source.sorting, for: source.session)
        XCTAssertNil(model.sorting)
        XCTAssertFalse(model.checkedSession)
    }

    @MainActor
    func testLinkedNavigationRespectsProbeSelectionAndRetiresStaleFigures() async throws {
        let source = try fixture()
        let url = source.session.deletingLastPathComponent().appendingPathComponent("regular_ProbeA.rfmap")
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [[[[1.0]]], [[[2.0]]], [[[3.0]]]], "unitsSpikeCountsSize": [3, 1, 1, 1],
            "unitPool": [17, 42, 99], "xPositions": [0.0], "yPositions": [0.0], "timeBinEdges": [0.0, 0.1],
        ], occupancyTimeSec: 0.1, occupancyTimeSecSize: [1, 1])
        try JSONSerialization.data(withJSONObject: payload).write(to: url)
        let store = RFMappingStore(initialData: try RFMappingData(url: url), loadDefault: false,
                                   discoverJSONChoices: false, discoverCompanions: false, unitQualityFilterEnabled: false,
                                   preferences: UserDefaults(suiteName: UUID().uuidString)!)
        let model = AutocorrelogramModel(store: store)
        model.documentChanged(from: nil, to: model.document)
        _ = await model.resolveSource()
        XCTAssertEqual(model.sorting, source.sorting)
        await model.refresh()
        XCTAssertEqual(model.currentPlot?.unitID, 17)
        store.selectUnitID(42)
        XCTAssertNil(model.currentPlot)
        await model.refresh()
        XCTAssertNotNil(model.plotError)
        store.selectUnitID(99)
        await model.refresh()
        XCTAssertEqual(model.currentPlot?.unitID, 99)
        XCTAssertNil(model.plotError)
        store.setProbeFilteredUnitIDs([17, 99])
        model.stepUnit(-1)
        XCTAssertEqual(store.selectedUnitID, 17)
        model.stepUnit(-1)
        XCTAssertEqual(store.selectedUnitID, 99)
        model.selectedUnit = 42
        XCTAssertEqual(store.selectedUnitID, 99)
    }

    @MainActor
    func testThreeExportFormatsUseSameWhiteFigure() throws {
        let source = try fixture()
        let plot = try CorrelogramFigure(histogram: source.spikes(unitID: 17).histogram(binMS: 1, windowMS: 12), source: source)
        let png = try plot.export(.png)
        let raster = try XCTUnwrap(NSBitmapImageRep(data: png))
        XCTAssertEqual(raster.pixelsWide, 1400)
        XCTAssertEqual(raster.pixelsHigh, 800)
        let background = try XCTUnwrap(raster.colorAt(x: 0, y: 0)?.usingColorSpace(.deviceRGB))
        XCTAssertEqual(background.alphaComponent, 1)
        XCTAssertEqual(background.redComponent, 1, accuracy: 0.001)
        let svg = try XCTUnwrap(String(data: plot.export(.svg), encoding: .utf8))
        XCTAssertTrue(svg.contains("Unit 17"))
        XCTAssertTrue(svg.contains("data:image/png;base64,"))
        let pdf = try XCTUnwrap(CGPDFDocument(CGDataProvider(data: plot.export(.pdf) as CFData)!))
        XCTAssertEqual(pdf.numberOfPages, 1)
        XCTAssertEqual(pdf.page(at: 1)?.getBoxRect(.mediaBox).size, CGSize(width: 504, height: 288))
    }

    func testAllSampleBoundsAndVectorShapes() throws {
        for bad in [Int32(-1), 10_000] {
            let source = try fixture(samples: [1, bad], ids: [17, 99])
            XCTAssertThrowsError(try source.spikes(unitID: 17))
        }
        let source = try fixture(samples: [10], ids: [17, 99])
        XCTAssertThrowsError(try source.spikes(unitID: 17))
        let clusters = source.sorting.appendingPathComponent("spike_clusters.npy")
        try writeVector([1, 2, 3, 4], to: clusters, shape: [2, 2])
        XCTAssertThrowsError(try source.availableUnits())
        try writeVector([1], to: clusters, dtype: "<f4")
        XCTAssertThrowsError(try source.availableUnits())
        try writeVector([], to: clusters)
        XCTAssertEqual(try source.availableUnits(), [])
    }
}
