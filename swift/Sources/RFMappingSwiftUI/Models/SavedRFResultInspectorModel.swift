import Foundation

struct SavedRFResultInspectorModel {
    let unitID: Int?
    let groups: [SavedRFInspectorGroup]

    init(source: RFMappingData?, unitID: Int?, results: [String: SavedRFResult], errors: [String: String], layers: [RFOverlayLayer]) {
        self.unitID = unitID
        guard let unitID else {
            groups = []
            return
        }
        var groups: [SavedRFInspectorGroup] = []
        for layer in layers {
            let result = results[layer.resultKey]
            let row = SavedRFInspectorRow(layer: layer, unitID: unitID, result: result,
                                          error: errors[layer.resultKey], source: source)
            if let index = groups.firstIndex(where: {
                $0.dimension == layer.dimension && $0.timeRange == result?.timeRangeSeconds
            }) {
                groups[index].rows.append(row)
            } else {
                groups.append(SavedRFInspectorGroup(id: groups.count, dimension: layer.dimension,
                                                    timeRange: result?.timeRangeSeconds, rows: [row]))
            }
        }
        self.groups = groups
    }
}

struct SavedRFInspectorGroup: Identifiable {
    let id: Int
    let dimension: String
    let timeRange: [Double]?
    var rows: [SavedRFInspectorRow]

    var title: String {
        guard let timeRange else { return dimension.uppercased() }
        return dimension.uppercased() + String(format: " · %g–%g ms", timeRange[0] * 1000, timeRange[1] * 1000)
    }

    var sharedStatistics: SavedRFResultStatistics? {
        guard rows.count > 1, let first = rows.first?.statistics,
              rows.allSatisfy({ row in
                  guard let current = row.statistics else { return false }
                  return first.sharesBaseline(with: current)
              }) else { return nil }
        return first
    }
}

struct SavedRFInspectorRow: Identifiable {
    let layer: RFOverlayLayer
    let unitID: Int
    let result: SavedRFResult?
    let error: String?
    let statistics: SavedRFResultStatistics?
    var id: RFOverlayLayer { layer }

    init(layer: RFOverlayLayer, unitID: Int, result: SavedRFResult?, error: String?, source: RFMappingData?) {
        self.layer = layer
        self.unitID = unitID
        self.result = result
        self.error = error
        statistics = result.map { SavedRFResultStatistics.calculate(result: $0, source: source, unitID: unitID) }
    }

    var status: String { result?.unitStatus(unitID) ?? "Unavailable" }

    var centers: String {
        guard let result, let unit = result.forUnit(unitID) else { return "" }
        var centers: [String] = []
        for y in unit.center.indices {
            for x in unit.center[y].indices where unit.center[y][x] {
                if result.dimension == "2d" {
                    centers.append(String(format: "(%g, %g)", result.xPositions[x], result.yPositions[y]))
                } else if result.axis == "x" {
                    centers.append(String(format: "X %g", result.xPositions[x]))
                } else {
                    centers.append(String(format: "Y %g", result.yPositions[y]))
                }
            }
        }
        let suffix = centers.count > 3 ? "; +\(centers.count - 3) more" : ""
        return centers.prefix(3).joined(separator: "; ") + suffix
    }

    var details: String {
        guard let result else { return error ?? "No saved result" }
        return (statistics.map { $0.detailsText + "\n\n" } ?? "") + result.diagnostics(for: unitID)
    }
}

extension SavedRFResult {
    func unitStatus(_ unitID: Int) -> String {
        if unitQC(unitID)?["keep"] == .bool(false) { return "Excluded by QC" }
        guard let unit = forUnit(unitID) else { return "Unit not saved" }
        let count = unit.mask.joined().filter { $0 }.count
        if count == 0, untestableGreyUnits.contains(unitID) { return "Not testable (grey SD = 0)" }
        return count == 0 ? "No RF detected" : "\(count) detected \(count == 1 ? "bin" : "bins")"
    }
}
