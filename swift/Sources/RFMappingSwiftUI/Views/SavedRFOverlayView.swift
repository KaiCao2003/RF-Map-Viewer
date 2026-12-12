import SwiftUI

func savedRFColor(_ hex: String) -> Color {
    let value = UInt64(hex.dropFirst(), radix: 16) ?? 0
    return Color(red: Double((value >> 16) & 255) / 255,
                 green: Double((value >> 8) & 255) / 255,
                 blue: Double(value & 255) / 255)
}

func savedRFStroke(polarity: RFResultPolarity, settings: ViewerDisplayDefaults, resultOnly: Bool) -> StrokeStyle {
    StrokeStyle(lineWidth: settings.overlayWidth, dash: polarity == .inhibitory && (!resultOnly || settings.overlayBorderStyle == .outlines) ? [5, 3] : [])
}

private func drawRegion(context: inout GraphicsContext, grid: NativeOverlayGrid, points: [(Int, Int)],
                        color: Color, stroke: StrokeStyle, filled: Bool, outlines: Bool) {
    if outlines {
        var mask = Array(repeating: Array(repeating: false, count: grid.columns), count: grid.rows)
        for (x, y) in points { mask[y][x] = true }
        context.stroke(grid.contour(mask: mask), with: .color(color), style: stroke)
    } else {
        for (x, y) in points {
            let path = grid.path(x: x, y: y)
            if filled { context.fill(path, with: .color(color)) }
            context.stroke(path, with: .color(color), style: stroke)
        }
    }
}

func drawRFOverlays(context: inout GraphicsContext, grid: NativeOverlayGrid, cells: [RFOverlayCell],
                    preview: RFDetectionPreview?, settings: ViewerDisplayDefaults, resultOnly: Bool) {
    guard grid.rows > 0, grid.columns > 0 else { return }
    let outlines = settings.overlayBorderStyle == .outlines
    let byPolarity = Dictionary(grouping: cells, by: \.polarity)
    for polarity in RFResultPolarity.allCases {
        guard let layer = byPolarity[polarity] else { continue }
        let regions = Dictionary(grouping: layer, by: \.membership)
        for membership in 1...3 {
            guard let region = regions[membership] else { continue }
            drawRegion(context: &context, grid: grid, points: region.map { ($0.x, $0.y) },
                       color: savedRFColor(settings.overlayColor(membership: membership, polarity: polarity)),
                       stroke: savedRFStroke(polarity: polarity, settings: settings, resultOnly: resultOnly),
                       filled: resultOnly && !outlines, outlines: outlines)
        }
        if resultOnly {
            for cell in layer {
                if cell.center2D { drawSavedCenter(context: &context, at: grid.center(x: cell.x, y: cell.y), triangle: false) }
                if cell.center1D { drawSavedCenter(context: &context, at: grid.axisMarker(x: cell.x, y: cell.y, axis: cell.oneDAxis), triangle: true) }
            }
        }
    }
    guard !resultOnly, let preview, preview.cells.allSatisfy({
        (0..<grid.columns).contains($0.x) && (0..<grid.rows).contains($0.y)
    }) else { return }
    for (overlap, cells) in Dictionary(grouping: preview.cells, by: \.overlap) {
        drawRegion(context: &context, grid: grid, points: cells.map { ($0.x, $0.y) },
                   color: savedRFColor(overlap ? "#853bb3" : "#007f83"), stroke: StrokeStyle(lineWidth: 3),
                   filled: false, outlines: outlines)
    }
    for cell in preview.cells where cell.center {
        let p = grid.center(x: cell.x, y: cell.y)
        let mark = Path(ellipseIn: CGRect(x: p.x - 3, y: p.y - 3, width: 6, height: 6))
        context.fill(mark, with: .color(savedRFColor("#24323d")))
        context.stroke(mark, with: .color(.white), lineWidth: 1)
    }
}

private func drawSavedCenter(context: inout GraphicsContext, at point: CGPoint, triangle: Bool) {
    var path = Path()
    if triangle {
        path.move(to: CGPoint(x: point.x, y: point.y - 4))
        path.addLine(to: CGPoint(x: point.x - 4, y: point.y + 4))
        path.addLine(to: CGPoint(x: point.x + 4, y: point.y + 4))
        path.closeSubpath()
    } else {
        path.move(to: CGPoint(x: point.x - 4, y: point.y - 4))
        path.addLine(to: CGPoint(x: point.x + 4, y: point.y + 4))
        path.move(to: CGPoint(x: point.x - 4, y: point.y + 4))
        path.addLine(to: CGPoint(x: point.x + 4, y: point.y - 4))
    }
    if triangle { context.fill(path, with: .color(.white)) }
    else { context.stroke(path, with: .color(.white), lineWidth: 4) }
    context.stroke(path, with: .color(.black), lineWidth: 2)
}


struct RFOverlayLayerControls: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        Toggle("RF overlap", isOn: Binding(
            get: { store.overlayEnabled },
            set: store.setOverlayEnabled
        ))
        ForEach(RFOverlayLayer.allCases) { layer in
            Toggle(layer.title, isOn: Binding(
                get: { store.overlayLayers.contains(layer) },
                set: { store.setOverlayLayer(layer, enabled: $0) }
            ))
        }
    }
}

struct SavedRFOverlayLegend: View {
    let settings: ViewerDisplayDefaults
    let cells: [RFOverlayCell]
    let resultOnly: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            ForEach(RFResultPolarity.allCases) { polarity in
                let memberships = Set(cells.lazy.filter { $0.polarity == polarity }.map(\.membership))
                if !memberships.isEmpty {
                    HStack(spacing: 10) {
                        Text(polarity.rawValue.capitalized).fontWeight(.semibold)
                        if memberships.contains(1) { entry("2D", membership: 1, polarity: polarity) }
                        if memberships.contains(2) { entry("1D", membership: 2, polarity: polarity) }
                        if memberships.contains(3) { entry("Overlap", membership: 3, polarity: polarity) }
                    }
                }
            }
        }.font(.caption)
    }

    private func entry(_ label: String, membership: Int, polarity: RFResultPolarity) -> some View {
        HStack(spacing: 4) {
            let color = savedRFColor(settings.overlayColor(membership: membership, polarity: polarity))
            Rectangle()
                .fill(resultOnly && settings.overlayBorderStyle == .bins ? color : Color.clear)
                .stroke(color,
                        style: savedRFStroke(polarity: polarity, settings: settings, resultOnly: resultOnly))
                .frame(width: 10, height: 10)
            Text(label)
        }
    }
}
