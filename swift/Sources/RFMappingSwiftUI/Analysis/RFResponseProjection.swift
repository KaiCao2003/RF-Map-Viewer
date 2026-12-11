import Foundation

struct DisplayTemporalMetrics {
    let total: [[Double]]
    let delay: OptionalMatrix
    let entropy: OptionalMatrix
}

/// Projects one selected unit onto the visible spatial grid. The viewer owns the
/// caches so changing documents releases both data and projections together.
struct RFResponseProjection {
    let data: RFMappingData
    let unitIndex: Int
    let xGroups: [AxisGroup]
    let yGroups: [AxisGroup]
    let valueMode: ResponseValueMode
    let smoothRadius: Int

    static func difference(_ a: Double?, _ b: Double?) -> Double? {
        guard let a, let b else { return nil }
        return a - b
    }

    static func difference(_ a: OptionalMatrix, _ b: OptionalMatrix) -> OptionalMatrix {
        zip(a, b).map { left, right in zip(left, right).map { difference($0, $1) } }
    }

    /// Pool counts and presentation-based response exposure before normalization.
    func responseMatrix(sourceStart: Int, sourceEnd: Int, smoothingRadius: Int) -> OptionalMatrix {
        let observations = yGroups.map { yGroup in
            xGroups.map { xGroup in
                data.spatialObservations(
                    unitIndex: unitIndex,
                    yGroup: yGroup,
                    xGroup: xGroup,
                    start: sourceStart,
                    end: sourceEnd
                )
            }
        }
        return responsePlotMatrix(observations: observations, smoothingRadius: smoothingRadius)
    }

    private func responsePlotMatrix(
        observations: [[RFSpatialObservations]],
        smoothingRadius: Int
    ) -> OptionalMatrix {
        let valid = observations.map { row in
            row.map {
                $0.sourcePixelCount > 0 && $0.occupancyTimeSeconds > 0
                    && (valueMode == .spikeCount || ($0.responseExposureSeconds ?? 0) > 0)
            }
        }

        if valueMode == .spikeCount {
            var matrix: OptionalMatrix = observations.map { row in
                row.map { value in
                    guard value.sourcePixelCount > 0 else { return nil }
                    return value.count / Double(value.sourcePixelCount)
                }
            }
            matrix = smoothMatrix(matrix, radius: smoothingRadius)
            return matrix.enumerated().map { yIndex, row in
                row.enumerated().map { xIndex, value in
                    valid[yIndex][xIndex] ? value : nil
                }
            }
        }

        var pooledCounts: OptionalMatrix = observations.map { row in
            row.map { value in value.sourcePixelCount > 0 && (value.responseExposureSeconds ?? 0) > 0 ? value.count : nil }
        }
        var pooledExposure: OptionalMatrix = observations.map { row in
            row.map { value in
                value.sourcePixelCount > 0 && (value.responseExposureSeconds ?? 0) > 0 ? value.responseExposureSeconds : nil
            }
        }
        pooledCounts = smoothMatrix(pooledCounts, radius: smoothingRadius)
        pooledExposure = smoothMatrix(pooledExposure, radius: smoothingRadius)
        return pooledCounts.enumerated().map { yIndex, row in
            row.enumerated().map { xIndex, count in
                guard valid[yIndex][xIndex],
                      let count,
                      let exposure = pooledExposure[yIndex][xIndex],
                      exposure > 0 else {
                    return nil
                }
                return count / exposure
            }
        }
    }

    func temporalMap(groups: [AxisGroup], centersMS: [Double]) -> DisplayTemporalMetrics {
        let nativeGroups = (0..<data.nBins).map { AxisGroup(start: $0, end: $0) }
        let native = data.spatialObservationFrames(
            unitIndex: unitIndex, timeGroups: nativeGroups, yGroups: yGroups, xGroups: xGroups
        ).map { observations in
            smoothMatrix(observations.map { row in
                row.map { value -> Double? in
                    guard value.sourcePixelCount > 0 else { return nil }
                    return value.count / Double(value.sourcePixelCount)
                }
            }, radius: smoothRadius)
        }
        var total = Array(repeating: Array(repeating: 0.0, count: xGroups.count), count: yGroups.count)
        var delay = Array(repeating: Array<Double?>(repeating: nil, count: xGroups.count), count: yGroups.count)
        var entropy = Array(repeating: Array<Double?>(repeating: nil, count: xGroups.count), count: yGroups.count)
        for y in yGroups.indices {
            for x in xGroups.indices {
                guard native[0][y][x] != nil else { continue }
                let histogram = native.map { $0[y][x] ?? 0 }
                let metrics = Self.temporalMetrics(histogram: histogram, groups: groups, edges: data.timeBinEdges)
                total[y][x] = metrics.total
                if let peak = metrics.peakBin {
                    delay[y][x] = centersMS[peak]
                }
                entropy[y][x] = metrics.entropy
            }
        }
        return DisplayTemporalMetrics(total: total, delay: delay, entropy: entropy)
    }

    /// Compare count rates for unequal intervals, while entropy always uses
    /// the full native histogram. Equal rates retain the first interval.
    static func temporalMetrics(
        histogram: [Double],
        groups: [AxisGroup],
        edges: [Double]
    ) -> (total: Double, peakBin: Int?, entropy: Double) {
        let total = compensatedSum(histogram)
        guard total > 0, !groups.isEmpty else { return (total, nil, 0) }
        let rates = groups.map {
            compensatedSum(histogram[$0.start...$0.end])
                / (edges[$0.end + 1] - edges[$0.start])
        }
        var peak = 0
        for bin in rates.indices.dropFirst() where rates[bin] > rates[peak] { peak = bin }
        let entropy: Double
        if histogram.count > 1 {
            entropy = -compensatedSum(histogram.filter { $0 > 0 }.map {
                let probability = $0 / total
                return probability * log(probability)
            }) / log(Double(histogram.count))
        } else {
            entropy = 0
        }
        return (total, peak, entropy)
    }

    func timeline(groups: [AxisGroup]) -> TimelineMatrixSnapshot {
        let matrices = data.spatialObservationFrames(
            unitIndex: unitIndex,
            timeGroups: groups,
            yGroups: yGroups,
            xGroups: xGroups
        ).map { responsePlotMatrix(observations: $0, smoothingRadius: smoothRadius) }
        var sharedHigh = 0.0
        for prepared in matrices {
            for row in prepared {
                for value in row {
                    if let value, value.isFinite { sharedHigh = max(sharedHigh, value) }
                }
            }
        }
        return TimelineMatrixSnapshot(
            timeGroups: groups,
            matrices: matrices,
            totals: allPositionsTimelineValues(groups: groups),
            sharedHigh: max(sharedHigh, 1.0)
        )
    }

    func allPositionsTimelineValues(groups: [AxisGroup]) -> [Double] {
        if valueMode == .spikeCount {
            let totals = data.metrics(for: unitIndex).binTotals
            return groups.map { compensatedSum(totals[$0.start...$0.end]) }
        }
        guard let presentations = data.stimulusPresentationCounts else { return [] }
        let totalPresentations = compensatedSum(presentations.enumerated().flatMap { y, row in
            row.enumerated().compactMap { x, count in data.occupancyTimeSeconds[y][x] > 0 ? count : nil }
        })
        guard totalPresentations > 0 else { return Array(repeating: 0, count: groups.count) }
        return zip(data.countWindows(unitIndex: unitIndex, timeGroups: groups), groups).map { frame, group in
            compensatedSum(frame.joined()) / (totalPresentations * data.timeSpanSeconds(start: group.start, end: group.end))
        }
    }
}
