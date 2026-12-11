struct HeatmapPlot {
    let matrix: OptionalMatrix
    let xGroups: [AxisGroup]
    let yGroups: [AxisGroup]
    let low: Double
    let high: Double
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
