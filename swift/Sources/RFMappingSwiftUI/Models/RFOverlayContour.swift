import Foundation

enum RFOverlayBorderStyle: String, Codable, CaseIterable {
    case bins = "Individual bins"
    case outlines = "Region outlines"
}

struct RFContourRun: Equatable {
    let horizontal: Bool
    let edge: Int
    let start: Int
    let end: Int
}

/// Coordinates are native bin edges. Only a complete angular axis joins
/// its last and first columns. Interior holes have their own boundaries.
func rfContourRuns(mask: [[Bool]], wrapColumns: Bool) -> [RFContourRun] {
    guard let width = mask.first?.count, width > 0 else { return [] }
    let height = mask.count
    var runs: [RFContourRun] = []
    func scan(horizontal: Bool, edges: Int, length: Int, boundary: (Int, Int) -> Bool) {
        for edge in 0..<edges {
            var start: Int?
            for offset in 0...length {
                if offset < length && boundary(edge, offset) {
                    if start == nil { start = offset }
                } else if let first = start {
                    runs.append(RFContourRun(horizontal: horizontal, edge: edge, start: first, end: offset))
                    start = nil
                }
            }
        }
    }
    scan(horizontal: true, edges: height + 1, length: width) { y, x in
        (y > 0 && mask[y - 1][x]) != (y < height && mask[y][x])
    }
    scan(horizontal: false, edges: wrapColumns ? width : width + 1, length: height) { x, y in
        let previous = x == 0 ? (wrapColumns && mask[y][width - 1]) : mask[y][x - 1]
        return previous != (x < width && mask[y][x])
    }
    return runs
}

/// Display coordinates of every native bin edge after pooling into groups.
func rfDisplayEdges(groups: [AxisGroup], reversed: Bool) -> [CGFloat] {
    let count = groups.reduce(0) { $0 + $1.end - $1.start + 1 }
    var edges = Array(repeating: CGFloat.zero, count: count + 1)
    for (index, group) in groups.enumerated() {
        let size = group.end - group.start + 1
        for offset in 0...size {
            edges[group.start + offset] = CGFloat(index) + CGFloat(reversed ? size - offset : offset) / CGFloat(size)
        }
    }
    return edges
}
