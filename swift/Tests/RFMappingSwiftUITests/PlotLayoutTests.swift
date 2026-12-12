import CoreGraphics
import SwiftUI
import XCTest
@testable import RFMappingSwiftUI

@MainActor
final class PlotLayoutTests: XCTestCase {
    private let referenceAspect = CGFloat(singletonYReferenceColumns)
        / CGFloat(singletonYReferenceRows)

    func testPDFColorbarAndAdjacentBinsHaveNoWhiteSeams() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".pdf")
        defer { try? FileManager.default.removeItem(at: url) }
        var pageBox = CGRect(x: 0, y: 0, width: 160, height: 160)
        let grid = CGRect(x: 6.25, y: 12, width: 80.5, height: 136)
        let image = ImageRenderer(content: Canvas { context, _ in
            for row in 0..<5 {
                for column in 0..<3 {
                    let cell = plotCellFillRect(in: grid, column: column, row: row,
                                                width: grid.width / 3, height: grid.height / 5)
                    context.fill(Path(cell), with: .color(.black), style: FillStyle(antialiased: false))
                }
            }
            drawColorbar(context: &context, x: 100, y: 12, height: 136, low: 0, high: 1,
                         palette: .sequential(.gray), suffix: "", hasMissing: false)
        }.frame(width: 160, height: 160).background(Color.white))
        let pdf = try XCTUnwrap(CGContext(url as CFURL, mediaBox: &pageBox, nil))
        pdf.beginPDFPage(nil)
        image.render { _, draw in draw(pdf) }
        pdf.endPDFPage()
        pdf.closePDF()
        let document = try XCTUnwrap(CGPDFDocument(url as CFURL))
        let page = try XCTUnwrap(document.page(at: 1))
        for scale in [1.0, 1.375, 2.0] {
            let side = Int(160 * scale)
            let output = try XCTUnwrap(CGContext(
                data: nil, width: side, height: side, bitsPerComponent: 8, bytesPerRow: 0,
                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
            ))
            output.scaleBy(x: scale, y: scale)
            output.drawPDFPage(page)
            let pixels = try XCTUnwrap(output.data).assumingMemoryBound(to: UInt8.self)
            let rows = Int(16 * scale)..<Int(144 * scale)
            let ramp = rows.map { Int(pixels[$0 * output.bytesPerRow + 4 * Int(108 * scale)]) }
            XCTAssertGreaterThan(abs(try XCTUnwrap(ramp.last) - XCTUnwrap(ramp.first)), 190)
            XCTAssertTrue(zip(ramp, ramp.dropFirst()).allSatisfy { abs($0 - $1) < 5 })
            let columns = Int(9 * scale)..<Int(84 * scale)
            XCTAssertTrue(rows.allSatisfy { row in
                columns.allSatisfy { pixels[row * output.bytesPerRow + 4 * $0] < 4 }
            })
        }
    }

    private func makePlot(columns: Int, rows: Int) -> HeatmapPlot {
        HeatmapPlot(
            matrix: Array(
                repeating: Array(repeating: Double?.some(1), count: columns),
                count: rows
            ),
            xGroups: (0..<columns).map { AxisGroup(start: $0, end: $0) },
            yGroups: (0..<rows).map { AxisGroup(start: $0, end: $0) },
            low: 0,
            high: 1
        )
    }

    private func makeData(columns: Int, rows: Int, bins: Int = 3, edges: [Double]? = nil) throws -> RFMappingData {
        let unit = (0..<rows).map { yIndex in
            (0..<columns).map { xIndex in
                (0..<bins).map { binIndex in
                    Double(1 + yIndex + xIndex + binIndex)
                }
            }
        }
        let payload = currentRFSchemaPayload([
            "unitsSpikeCounts": [unit],
            "unitsSpikeCountsSize": [1, rows, columns, bins],
            "unitPool": [17],
            "xPositions": (0..<columns).map(Double.init),
            "yPositions": (0..<rows).map(Double.init),
            "timeBinEdges": edges ?? (0...bins).map { Double($0) / 10.0 },
        ], occupancyTimeSec: Array(
            repeating: Array(repeating: 0.1, count: columns),
            count: rows
        ), occupancyTimeSecSize: [rows, columns])
        return try RFMappingData(
            data: JSONSerialization.data(withJSONObject: payload),
            url: URL(fileURLWithPath: "/tmp/singleton-y-layout.rfmap")
        )
    }

    func testCalibratedPolarSectorsKeepSourceOrderAndHeadDirection() throws {
        let url = URL(fileURLWithPath: "/tmp/regular.rfmap")
        let native = RFMappingData.spatialAxis([0, 90, 180, 270], metadata: [:], url: url)
        XCTAssertEqual(native.edges, [-45, 45, 135, 225, 315])
        let reverse = RFMappingData.spatialAxis([90, 30, -10], metadata: [:], url: url)
        XCTAssertEqual(reverse.edges, [120, 60, 10, -30])
        let wrapped = RFMappingData.spatialAxis([270, 0, 90, 180], metadata: [:], url: url)
        XCTAssertEqual(wrapped.edges, [225, 315, 405, 495, 585])
        let layout = PolarLayout(center: .zero, scale: 1, azimuthEdges: native.edges,
            xGroups: (0..<4).map { AxisGroup(start: $0, end: $0) },
            yGroups: [AxisGroup(start: 0, end: 0)], ringRows: [0], ringSpan: 1)
        let r = CGFloat(innerBlankRows) + 0.5
        XCTAssertEqual(polarCell(at: CGPoint(x: 0, y: -r), layout: layout)?.cell.xStart, 0)
        XCTAssertEqual(polarCell(at: CGPoint(x: r, y: 0), layout: layout)?.cell.xStart, 1)
        let calibrations: [String: RFMapJSONValue] = ["isRotation": .bool(true), "isFineResolution": .bool(true),
                                                     "screenDeg": .number(360), "screenWidthPix": .number(960)]
        let moving = RFMappingData.spatialAxis((0..<960).map(Double.init), metadata: calibrations, url: url)
        XCTAssertTrue(moving.pixels)
        XCTAssertEqual(try XCTUnwrap(moving.edges.last) - (try XCTUnwrap(moving.edges.first)), 360, accuracy: 1e-9)
        XCTAssertEqual((moving.edges[480] + moving.edges[481]) / 2, 0, accuracy: 1e-9)
    }

    func testNativePixelAndExplicitAngularCalibrationsMatchViewerRules() {
        let source = URL(fileURLWithPath: "/tmp/regular_261201_1.rfmap")
        let square = RFMappingData.spatialAxis([-90, 0, 90], metadata: [:], url: source)
        XCTAssertEqual(square.xUnit, "°")
        XCTAssertTrue(square.squareStimulus)
        let grouped = RFMappingData.spatialAxis([40, 80], metadata: [
            "xUnits": .string("pixels"), "total_deg": .number(100), "screenDeg": .number(300)
        ], url: source)
        XCTAssertEqual(grouped.edges, [-50, 0, 50])
        let moving = URL(fileURLWithPath: "/tmp/rotation_261201_1.rfmap")
        let fallback = RFMappingData.spatialAxis([0, 1], metadata: [
            "screenDeg": .number(400), "total_deg": .number(90)
        ], url: moving)
        XCTAssertEqual(fallback.edges, [-67.5, -22.5, 22.5])
        XCTAssertEqual(RFMappingData.spatialAxis([0, 1], metadata: ["screenWidthPix": .number(0)], url: moving).edges, [])
        XCTAssertEqual(RFMappingData.spatialAxis([0], metadata: ["total_deg": .number(180)], url: source).edges, [-180, 180])
    }

    func testDenseGridFitsACompactWindowAndKeepsEndpointTicks() throws {
        let data = try makeData(columns: 960, rows: 1, bins: 1)
        let store = RFMappingStore(initialData: data, loadDefault: false, discoverJSONChoices: false,
                                   discoverCompanions: false, unitQualityFilterEnabled: false)
        let layout = makeHeatmapLayout(size: CGSize(width: 480, height: 360), plot: store.currentHeatmapPlot())
        XCTAssertGreaterThanOrEqual(layout.x0, 0)
        XCTAssertLessThanOrEqual(layout.x0 + layout.gridWidth, 480)
        let indices = axisTickIndices(count: 960, extent: layout.gridWidth, spacing: 42)
        XCTAssertEqual(indices.first, 0)
        XCTAssertEqual(indices.last, 959)
        XCTAssertLessThan(indices.count, 10)
    }

    func testTimelineChartCentersAndHitTargetsUsePhysicalTime() throws {
        let data = try makeData(columns: 1, rows: 1, bins: 2, edges: [-0.01, 0, 0.09])
        let store = RFMappingStore(initialData: data, loadDefault: false, discoverJSONChoices: false,
                                   discoverCompanions: false)
        store.timeResolutionMS = 10
        let layout = makeTimelineExportLayout(store: store, width: 800, height: 500)
        XCTAssertEqual(layout.displayBins, 2)
        XCTAssertEqual(layout.centerX(for: 0), layout.xPosition(ms: -5), accuracy: 1e-8)
        XCTAssertEqual(layout.centerX(for: 1), layout.xPosition(ms: 45), accuracy: 1e-8)
        XCTAssertEqual(layout.bin(atX: layout.xPosition(ms: -1)), 0)
        XCTAssertEqual(layout.bin(atX: layout.xPosition(ms: 0)), 1)
        XCTAssertEqual(ResponseValueMode.spikeCount.format(1.0 / 3.0), "0.3333")
    }

    func testSingletonYGridUsesThirtyBySevenTotalAspectAndRectangularInteraction() throws {
        let plot = makePlot(columns: 30, rows: 1)
        let layout = makeHeatmapLayout(
            size: CGSize(width: 600, height: 300),
            plot: plot,
            margins: EdgeInsets()
        )

        XCTAssertEqual(layout.gridWidth / layout.gridHeight, referenceAspect, accuracy: 1e-9)
        XCTAssertEqual(layout.cellHeight, layout.gridHeight, accuracy: 1e-9)
        XCTAssertGreaterThan(layout.cellHeight, layout.cellWidth)

        let expectedCell = CellRef(yStart: 0, yEnd: 0, xStart: 12, xEnd: 12)
        XCTAssertEqual(
            layout.cellRef(at: CGPoint(
                x: layout.x0 + 12.5 * layout.cellWidth,
                y: layout.y0 + 0.9 * layout.cellHeight
            )),
            expectedCell
        )
        let selectionRect = try XCTUnwrap(layout.rect(for: expectedCell))
        XCTAssertEqual(selectionRect.width, layout.cellWidth, accuracy: 1e-9)
        XCTAssertEqual(selectionRect.height, layout.cellHeight, accuracy: 1e-9)
        XCTAssertNil(layout.cellRef(at: CGPoint(
            x: layout.x0 + 12.5 * layout.cellWidth,
            y: layout.y0 + layout.gridHeight
        )))
    }

    func testMultirowGridRetainsSquareCells() {
        let dimensions = spatialGridDimensions(
            availableWidth: 200,
            availableHeight: 100,
            columns: 5,
            rows: 3,
            minimumCellWidth: 4
        )

        XCTAssertEqual(dimensions.cellWidth, dimensions.cellHeight, accuracy: 1e-9)
        XCTAssertEqual(dimensions.gridWidth, dimensions.cellWidth * 5, accuracy: 1e-9)
        XCTAssertEqual(dimensions.gridHeight, dimensions.cellHeight * 3, accuracy: 1e-9)
    }

    func testSingletonPolarRingSpansSevenVisualRowsForHitTestingAndSelection() throws {
        let data = try makeData(columns: 30, rows: 1)
        let store = RFMappingStore(
            initialData: data,
            loadDefault: false,
            discoverJSONChoices: false,
            discoverCompanions: false
        )
        let plot = makePlot(columns: 30, rows: 1)
        let layout = makePolarLayout(
            size: CGSize(width: 620, height: 420),
            store: store,
            plot: plot
        )

        XCTAssertEqual(layout.ringSpan, 7, accuracy: 1e-9)
        let pointInsideOuterPart = CGPoint(
            x: layout.center.x,
            y: layout.center.y - CGFloat(innerBlankRows + 6) * layout.scale
        )
        let hit = try XCTUnwrap(polarCell(at: pointInsideOuterPart, layout: layout))
        XCTAssertEqual(hit.ring, 0)
        XCTAssertEqual(hit.cell.yStart, 0)
        XCTAssertNotNil(polarPath(
            for: CellRef(yStart: 0, yEnd: 0, xStart: 0, xEnd: 0),
            layout: layout
        ))
        XCTAssertNil(polarCell(
            at: CGPoint(
                x: layout.center.x,
                y: layout.center.y - CGFloat(innerBlankRows + 8) * layout.scale
            ),
            layout: layout
        ))
    }

    func testMultirowPolarLayoutRetainsOneUnitRings() throws {
        let data = try makeData(columns: 5, rows: 3)
        let store = RFMappingStore(
            initialData: data,
            loadDefault: false,
            discoverJSONChoices: false,
            discoverCompanions: false
        )
        let layout = makePolarLayout(
            size: CGSize(width: 620, height: 420),
            store: store,
            plot: makePlot(columns: 5, rows: 3)
        )

        XCTAssertEqual(layout.ringSpan, 1, accuracy: 1e-9)
    }

    func testTimelineAndTimelineExportUseSingletonGeometryForBothFormats() throws {
        let data = try makeData(columns: 30, rows: 1, bins: 4)
        let store = RFMappingStore(
            initialData: data,
            loadDefault: false,
            discoverJSONChoices: false,
            discoverCompanions: false
        )
        store.spatialPlotFormat = .rectangular

        let rectangular = makeTimelineExportLayout(
            store: store,
            width: 800,
            height: 500
        )
        let rectangularMini = try XCTUnwrap(rectangular.miniLayouts.first)
        XCTAssertEqual(
            rectangularMini.gridWidth / rectangularMini.gridHeight,
            referenceAspect,
            accuracy: 1e-9
        )
        XCTAssertNotNil(rectangularMini.cellRef(at: CGPoint(
            x: rectangularMini.x0 + 0.5 * rectangularMini.cellWidth,
            y: rectangularMini.y0 + 0.9 * rectangularMini.cellHeight
        )))

        store.spatialPlotFormat = .polar
        let polar = makeTimelineExportLayout(
            store: store,
            width: 800,
            height: 500
        )
        let polarMini = try XCTUnwrap(polar.miniLayouts.first)
        let polarLayout = try XCTUnwrap(polarMini.polarLayout)
        XCTAssertEqual(polarLayout.ringSpan, 7, accuracy: 1e-9)
        XCTAssertNotNil(polarMini.cellRef(at: CGPoint(
            x: polarLayout.center.x,
            y: polarLayout.center.y - CGFloat(innerBlankRows + 6) * polarLayout.scale
        )))
    }
}
