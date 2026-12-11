struct RFCellReadout {
    let displayValues: [Double?]
    let selectedValue: Double?
    let totalValue: Double?
    let peakBin: Int?
    let delayMS: Double?
    let entropy: Double

    var peakValue: Double? { peakBin.flatMap { displayValues[$0] } }
}

extension RFResponseProjection {
    func cellReadout(
        for cell: CellRef, window: AxisGroup, baseline: AxisGroup?,
        groups: [AxisGroup], centersMS: [Double]
    ) -> RFCellReadout? {
        guard let x = xGroups.firstIndex(where: { $0.start <= cell.xStart && cell.xStart <= $0.end }),
              let y = yGroups.firstIndex(where: { $0.start <= cell.yStart && cell.yStart <= $0.end })
        else { return nil }

        // Each smoothing pass reaches one adjacent display bin. Using precisely this
        // neighborhood gives the plotted value without constructing a whole movie on hover.
        let xStart = max(0, x - smoothRadius)
        let yStart = max(0, y - smoothRadius)
        let localX = Array(xGroups[xStart...min(xGroups.count - 1, x + smoothRadius)])
        let localY = Array(yGroups[yStart...min(yGroups.count - 1, y + smoothRadius)])
        func projection(_ mode: ResponseValueMode) -> RFResponseProjection {
            RFResponseProjection(data: data, unitIndex: unitIndex, xGroups: localX, yGroups: localY,
                                 valueMode: mode, smoothRadius: smoothRadius)
        }
        func value(_ range: AxisGroup, from source: RFResponseProjection) -> Double? {
            source.responseMatrix(sourceStart: range.start, sourceEnd: range.end,
                                  smoothingRadius: smoothRadius)[y - yStart][x - xStart]
        }

        let response = projection(valueMode)
        let a = value(window, from: response)
        let selected: Double? = if let baseline { Self.difference(a, value(baseline, from: response)) } else { a }
        let counts = projection(.spikeCount)
        let histogram = (0..<data.nBins).map { value(AxisGroup(start: $0, end: $0), from: counts) ?? 0 }
        let temporal = Self.temporalMetrics(histogram: histogram, groups: groups, edges: data.timeBinEdges)
        return RFCellReadout(
            displayValues: groups.map { value($0, from: response) },
            selectedValue: selected, totalValue: value(AxisGroup(start: 0, end: data.nBins - 1), from: response),
            peakBin: temporal.peakBin, delayMS: temporal.peakBin.map { centersMS[$0] }, entropy: temporal.entropy
        )
    }
}
