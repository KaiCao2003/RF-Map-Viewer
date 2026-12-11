enum RFMapPalette: Equatable {
    case sequential(RFPalette)
    case difference

    init(_ palette: RFPalette, subtract: Bool) {
        self = subtract ? .difference : .sequential(palette)
    }

    var name: String {
        switch self {
        case .sequential(let palette): palette.rawValue
        case .difference: "Blue-White-Red"
        }
    }

    static func differenceRange(low: Double, high: Double) -> (low: Double, high: Double) {
        let magnitude = max(abs(low), abs(high))
        let limit = magnitude.isFinite && magnitude > 0 ? magnitude : 1
        return (-limit, limit)
    }
}

struct HeatmapPlot {
    let matrix: OptionalMatrix
    let xGroups: [AxisGroup]
    let yGroups: [AxisGroup]
    let low: Double
    let high: Double

    func withRange(_ range: FigureScalarRange?) -> HeatmapPlot {
        guard let range else { return self }
        return HeatmapPlot(matrix: matrix, xGroups: xGroups, yGroups: yGroups, low: range.vmin, high: range.vmax)
    }
}

struct RGBPlot {
    let total: OptionalMatrix
    let delay: OptionalMatrix
    let entropy: OptionalMatrix
    let reference: HeatmapPlot
    let maxTotal: Double
    let minDelay: Double
    let delaySpan: Double
}
