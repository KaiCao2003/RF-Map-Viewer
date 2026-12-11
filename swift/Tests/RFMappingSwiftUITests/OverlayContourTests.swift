import XCTest
@testable import RFMappingSwiftUI

final class OverlayContourTests: XCTestCase {
    func testJoinedBinsRetainHoleAndOnlyWrapOnAFullCircle() {
        let hole = [[true, true, true], [true, false, true], [true, true, true]]
        let runs = rfContourRuns(mask: hole, wrapColumns: false)
        XCTAssertEqual(runs.count, 8)
        XCTAssertTrue(runs.contains(RFContourRun(horizontal: true, edge: 1, start: 1, end: 2)))
        XCTAssertTrue(runs.contains(RFContourRun(horizontal: false, edge: 2, start: 1, end: 2)))
        XCTAssertEqual(rfContourRuns(mask: [[true, true]], wrapColumns: true).count, 2)
        XCTAssertEqual(rfContourRuns(mask: [[true, true]], wrapColumns: false).count, 4)
    }

    func testNativeEdgesPreserveUnequalGroupsUnderFlip() {
        let groups = [AxisGroup(start: 0, end: 1), AxisGroup(start: 2, end: 2)]
        XCTAssertEqual(rfDisplayEdges(groups: groups, reversed: false), [0, 0.5, 1, 2])
        XCTAssertEqual(rfDisplayEdges(groups: groups.reversed(), reversed: true), [2, 1.5, 1, 0])
    }
}
