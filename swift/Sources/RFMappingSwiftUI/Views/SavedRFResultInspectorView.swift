import SwiftUI

struct SavedRFResultInspectorView: View {
    private let model: SavedRFResultInspectorModel

    init(source: RFMappingData?, unitID: Int?, results: [String: SavedRFResult], errors: [String: String], layers: [RFOverlayLayer]) {
        model = SavedRFResultInspectorModel(source: source, unitID: unitID, results: results, errors: errors, layers: layers)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let unitID = model.unitID {
                Text("Unit \(unitID)").font(.headline)
                ForEach(model.groups) { group in
                    VStack(alignment: .leading, spacing: 8) {
                        Text(group.title).font(.headline)
                        if let shared = group.sharedStatistics { statisticsLabel(shared) }
                        ForEach(group.rows) { row in
                            VStack(alignment: .leading, spacing: 5) {
                                Text(row.layer.polarity.rawValue.capitalized + " · " + row.status)
                                    .fontWeight(.semibold)
                                if !row.centers.isEmpty { Text("Centers: " + row.centers) }
                                if let statistics = row.statistics {
                                    if group.sharedStatistics == nil { statisticsLabel(statistics) }
                                    Text((statistics.candidateThreshold ? "Candidate threshold: " : "Threshold: ")
                                         + (statistics.thresholdText ?? "unavailable"))
                                }
                                if let warning = row.result?.summaryWarning { Text(warning).foregroundStyle(.secondary) }
                                DisclosureGroup("Details") {
                                    Text(row.details).font(.system(.caption, design: .monospaced))
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                }
                            }
                            if row.id != group.rows.last?.id { Divider() }
                        }
                    }
                    Divider()
                }
                if model.groups.isEmpty { Text("No saved result layers selected.") }
            } else {
                Text("No unit selected")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .foregroundStyle(.black)
        .background(Color.white)
        .textSelection(.enabled)
    }

    private func statisticsLabel(_ statistics: SavedRFResultStatistics) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(statistics.meanSDText)
            if statistics.error == nil {
                Text([statistics.origin == "saved" ? "Saved" : "Current source", statistics.processingLabel, statistics.scope]
                    .filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}
