import SwiftUI

/// Both the saved sidecars and the live detector use native cell coordinates,
/// even when a displayed response pixel averages several source bins.
struct NativeOverlayGrid {
    private let xs: [CGFloat]
    private let ys: [CGFloat]
    private let polarCenter: CGPoint?
    let wraps: Bool

    init(layout: HeatmapLayout, flipY: Bool) {
        xs = rfDisplayEdges(groups: layout.xGroups, reversed: false).map { layout.x0 + $0 * layout.cellWidth }
        ys = rfDisplayEdges(groups: layout.yGroups, reversed: flipY).map { layout.y0 + $0 * layout.cellHeight }
        polarCenter = nil
        wraps = false
    }

    init(layout: PolarLayout, reversed: Bool) {
        xs = layout.azimuthEdges.indices.map { index in CGFloat(layout.theta(at: index)) }
        let rings = layout.ringRows.map { layout.yGroups[$0] }
        ys = rfDisplayEdges(groups: rings, reversed: reversed).map { (CGFloat(innerBlankRows) + $0 * layout.ringSpan) * layout.scale }
        polarCenter = layout.center
        wraps = abs(layout.totalDegrees - 360) < 1e-7
    }

    var rows: Int { ys.count - 1 }
    var columns: Int { xs.count - 1 }

    private func point(x: CGFloat, y: CGFloat) -> CGPoint {
        guard let center = polarCenter else { return CGPoint(x: x, y: y) }
        return CGPoint(x: center.x + y * cos(x), y: center.y - y * sin(x))
    }

    func center(x: Int, y: Int) -> CGPoint {
        point(x: (xs[x] + xs[x + 1]) / 2, y: (ys[y] + ys[y + 1]) / 2)
    }

    func axisMarker(x: Int, y: Int, axis: String?) -> CGPoint {
        let midY = (ys[y] + ys[y + 1]) / 2, midX = (xs[x] + xs[x + 1]) / 2
        if axis == "y" {
            return point(x: xs[0] - (polarCenter == nil ? 7 : 0), y: midY)
        }
        return point(x: midX, y: max(ys[0], ys[rows]) + 7)
    }

    func path(x: Int, y: Int) -> Path {
        if let center = polarCenter {
            return polarCellPath(center: center, scale: 1,
                                 rInner: min(ys[y], ys[y + 1]), rOuter: max(ys[y], ys[y + 1]),
                                 thetaStart: xs[x], thetaEnd: xs[x + 1],
                                 arcSegments: polarArcSampleCount(thetaStart: xs[x], thetaEnd: xs[x + 1]))
        }
        return Path(CGRect(x: xs[x], y: min(ys[y], ys[y + 1]),
                           width: xs[x + 1] - xs[x], height: abs(ys[y + 1] - ys[y])))
    }

    func contour(mask: [[Bool]]) -> Path {
        var path = Path()
        for run in rfContourRuns(mask: mask, wrapColumns: wraps) {
            if run.horizontal {
                let start = xs[run.start], end = xs[run.end], y = ys[run.edge]
                path.move(to: point(x: start, y: y))
                let steps = polarCenter == nil ? 1 : polarArcSampleCount(thetaStart: start, thetaEnd: end)
                for index in 1...steps {
                    path.addLine(to: point(x: start + (end - start) * CGFloat(index) / CGFloat(steps), y: y))
                }
            } else {
                path.move(to: point(x: xs[run.edge], y: ys[run.start]))
                path.addLine(to: point(x: xs[run.edge], y: ys[run.end]))
            }
        }
        return path
    }
}
