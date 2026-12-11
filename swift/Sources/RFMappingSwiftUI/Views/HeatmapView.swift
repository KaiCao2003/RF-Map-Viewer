import AppKit
import SwiftUI

enum HeatmapKind {
    case rf
    case results
    case delay
}

struct HeatmapView: View {
    @Bindable var store: RFMappingStore
    let kind: HeatmapKind
    var forExport = false
    var rfValueRange: FigureScalarRange? = nil

    var body: some View {
        GeometryReader { proxy in
            let size = proxy.size
            let plot = cachedPlot
            let layout = makeHeatmapLayout(size: size, plot: plot)

            ZStack(alignment: .topLeading) {
                Canvas { context, _ in
                    var context = context
                    drawHeatmap(
                        context: &context,
                        store: store,
                        plot: plot,
                        layout: layout,
                        title: title,
                        subtitle: subtitle,
                        palette: kind == .delay ? nil : store.rfMapPalette,
                        valueSuffix: kind == .delay ? " ms" : store.valueMode.suffix,
                        drawLegend: kind != .results,
                        drawInteraction: false,
                        resultOnly: kind == .results
                    )
                    if !forExport && kind != .delay {
                        drawRFOverlays(context: &context, grid: NativeOverlayGrid(layout: layout, flipY: store.flipY),
                                       cells: store.savedOverlayCells, preview: store.detectedRFPreview,
                                       settings: store.displayDefaults, resultOnly: kind == .results)
                    }
                }
                if !forExport {
                    RectangularPlotInteractionLayer(store: store, layout: layout, size: size)
                }
            }
            .accessibilityRepresentation {
                SpatialPlotAccessibilityRepresentation(
                    store: store,
                    title: title,
                    matrix: plot.matrix,
                    xGroups: plot.xGroups,
                    yGroups: plot.yGroups,
                    valueDescription: { y, x, value in
                        if kind == .results { return store.savedResultCellDescription(y: plot.yGroups[y], x: plot.xGroups[x]) }
                        if kind == .delay {
                            return value.map { String(format: "%.1f milliseconds", $0) } ?? "no delay"
                        }
                        return "\(store.valueMode.format(value)) \(store.valueMode.unit)"
                    }
                )
            }
        }
        .background(Color.white)
    }

    private var cachedPlot: HeatmapPlot {
        switch kind {
        case .rf:
            return store.currentHeatmapPlot().withRange(rfValueRange)
        case .results:
            return store.resultsHeatmapPlot()
        case .delay:
            return store.delayHeatmapPlot(floor: store.responseFloor)
        }
    }

    private var title: String {
        switch kind {
        case .rf:
            return "2D RF map - \(store.currentMatrixLabel())"
        case .results:
            return "Saved RF results · \(store.savedResultInterval)"
        case .delay:
            return "Delay map - peak displayed bin center"
        }
    }

    private var subtitle: String {
        guard store.hasSelectedUnit, let selectedUnitID = store.selectedUnitID else {
            return "Unit N/A"
        }
        return "Unit \(String(format: "%03d", store.unitIndex)) / cluster \(selectedUnitID)"
    }
}
