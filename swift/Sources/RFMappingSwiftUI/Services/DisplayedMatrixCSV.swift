import Foundation

struct DisplayedMatrixCSV {
    let data: RFMappingData
    let unitIndex: Int
    let plot: HeatmapPlot
    let display: ViewerSyncState
    let matrixLabel: String
    let timeResolutionMS: Double
    let displayRange: AxisGroup
    let timeBounds: (Double, Double)
    let subtractBounds: (Double, Double)?

    func text() -> String {
        let header = [
            "unit_index", "cluster_id", "y_index_0based", "y_index_matlab", "y_position",
            "x_index_0based", "x_index_matlab", "x_position", "value", "value_mode",
            "value_unit", "occupancy_time_sec_min", "occupancy_time_sec_max", "mode",
            "display_y_index_0based", "source_y_start_0based", "source_y_end_0based",
            "source_y_start_matlab", "source_y_end_matlab", "y_position_start", "y_position_end",
            "display_x_index_0based", "source_x_start_0based", "source_x_end_0based",
            "source_x_start_matlab", "source_x_end_matlab", "x_position_start", "x_position_end",
            "export_space", "time_resolution_ms", "rf_range_start_group_0based",
            "rf_range_end_group_0based", "rf_range_start_ms", "rf_range_end_ms",
            "display_x_bins", "display_y_bins", "smooth_radius", "flip_y", "palette", "source_json",
            "rf_subtract_enabled", "rf_subtract_start_ms", "rf_subtract_end_ms", "rf_window_operation"
        ]
        var text = csvRow(header) + "\r\n"
        let subtractStart = subtractBounds.map { String($0.0) } ?? ""
        let subtractEnd = subtractBounds.map { String($0.1) } ?? ""
        for (displayY, yGroup) in plot.yGroups.enumerated() {
            for (displayX, xGroup) in plot.xGroups.enumerated() {
                var minimum = Double.infinity, maximum = -Double.infinity
                for yIndex in yGroup.start...yGroup.end {
                    for xIndex in xGroup.start...xGroup.end {
                        let occupancy = data.occupancyTimeSeconds[yIndex][xIndex]
                        minimum = min(minimum, occupancy)
                        maximum = max(maximum, occupancy)
                    }
                }
                let value: String
                if plot.matrix.indices.contains(displayY), plot.matrix[displayY].indices.contains(displayX),
                   let matrixValue = plot.matrix[displayY][displayX] {
                    value = String(matrixValue)
                } else {
                    value = ""
                }
                var fields = [
                    String(unitIndex), String(data.clusterID(for: unitIndex)),
                    String(yGroup.start), String(yGroup.start + 1),
                    String((data.yPositions[yGroup.start] + data.yPositions[yGroup.end]) / 2.0),
                    String(xGroup.start), String(xGroup.start + 1),
                    String((data.xPositions[xGroup.start] + data.xPositions[xGroup.end]) / 2.0),
                    value, display.valueMode.rawValue, display.valueMode.unit,
                    String(minimum), String(maximum),
                    matrixLabel, String(displayY), String(yGroup.start), String(yGroup.end),
                    String(yGroup.start + 1), String(yGroup.end + 1),
                    String(data.yPositions[yGroup.start]), String(data.yPositions[yGroup.end])
                ]
                fields += [
                    String(displayX), String(xGroup.start), String(xGroup.end),
                    String(xGroup.start + 1), String(xGroup.end + 1),
                    String(data.xPositions[xGroup.start]), String(data.xPositions[xGroup.end]),
                    "displayed", formatMS(timeResolutionMS),
                    String(displayRange.start), String(displayRange.end),
                    String(timeBounds.0), String(timeBounds.1), String(plot.xGroups.count), String(plot.yGroups.count),
                    String(display.smoothRadius), display.flipY ? "True" : "False", display.rfMapPalette.name, data.url.path,
                    display.rfSubtractEnabled ? "True" : "False", subtractStart, subtractEnd,
                    display.rfSubtractEnabled ? "A - B" : "sum"
                ]
                text += csvRow(fields) + "\r\n"
            }
        }
        return text
    }

    private func csvRow(_ fields: [String]) -> String {
        fields.map(csvEscape).joined(separator: ",")
    }

    private func csvEscape(_ value: String) -> String {
        if value.contains(",") || value.contains("\"") || value.contains("\n") || value.contains("\r") {
            return "\"\(value.replacingOccurrences(of: "\"", with: "\"\""))\""
        }
        return value
    }
}
