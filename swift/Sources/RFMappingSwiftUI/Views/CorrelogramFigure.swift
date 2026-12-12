import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct CorrelogramFigure: View {
    private let title: String
    private let panels: [CorrelogramPanel]
    private let cross: Bool

    init(histogram: Autocorrelogram, source: ACGSource) {
        title = "\(source.title) · Unit \(histogram.unitID)"
        cross = false
        panels = [CorrelogramPanel(heading: nil, binMS: histogram.binMS, windowMS: histogram.windowMS,
                                  rates: histogram.rates, xLabel: "Lag (ms)", yLabel: "Conditional firing rate (Hz)",
                                  fill: Color(red: 41 / 255, green: 73 / 255, blue: 96 / 255))]
    }

    init(cross result: CrossCorrelogram) {
        title = result.source.title
        cross = true
        panels = result.pairs.map { pair in
            CorrelogramPanel(heading: "\(pair.reference) → \(pair.target)", binMS: result.binMS,
                             windowMS: result.windowMS, rates: pair.rates,
                             xLabel: "Lag from unit \(pair.reference) to unit \(pair.target) (ms)",
                             yLabel: "Firing rate (Hz)", fill: Color(red: 37 / 255, green: 40 / 255, blue: 45 / 255))
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            Text(title)
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(Color(white: 0.12))
                .lineLimit(1).truncationMode(.middle)
                .padding(.horizontal).padding(.top, 12)
            ForEach(panels.indices, id: \.self) { index in panels[index] }
        }
        .background(Color.white)
        .environment(\.colorScheme, .light)
    }

    @MainActor
    func export(_ format: FigureExportFormat) throws -> Data {
        // Logical layout at 100 pt/in, PDF at 72 pt/in and PNG at 200 px/in.
        let size = cross ? CGSize(width: 800, height: 320 * panels.count) : CGSize(width: 700, height: 400)
        let points = CGSize(width: size.width * 0.72, height: size.height * 0.72)
        let renderer = ImageRenderer(content: frame(width: size.width, height: size.height))
        renderer.proposedSize = ProposedViewSize(size)
        let failure = RFMappingError.invalidData("Could not render the correlogram.")
        if format == .pdf {
            let bytes = NSMutableData()
            var box = CGRect(origin: .zero, size: points)
            guard let consumer = CGDataConsumer(data: bytes),
                  let pdf = CGContext(consumer: consumer, mediaBox: &box, nil) else { throw failure }
            pdf.beginPDFPage(nil)
            pdf.scaleBy(x: 0.72, y: 0.72)
            renderer.render { _, draw in draw(pdf) }
            pdf.endPDFPage()
            pdf.closePDF()
            return bytes as Data
        }
        renderer.scale = 2
        guard let image = renderer.cgImage else { throw failure }
        let bitmap = NSBitmapImageRep(cgImage: image)
        bitmap.size = points
        guard let png = bitmap.representation(using: .png, properties: [:]) else { throw failure }
        if format == .png { return png }
        return Data(FigureExportRenderer.embeddedSVG(pngData: png, size: size, scale: 2, title: title).utf8)
    }
}

private struct CorrelogramPanel: View {
    let heading: String?
    let binMS: Double
    let windowMS: Double
    let rates: [Double]
    let xLabel: String
    let yLabel: String
    let fill: Color

    var body: some View {
        VStack(spacing: 0) {
            if let heading {
                Text(heading).font(.system(size: 14, weight: .medium)).foregroundStyle(.black).padding(.top, 5)
            }
            Canvas { context, size in draw(context: &context, size: size) }
                .accessibilityLabel("\(yLabel) by \(xLabel)")
                .accessibilityValue("Bin \(binMS.formatted()) milliseconds, maximum \((rates.max() ?? 0).formatted()) hertz")
        }
    }

    private func draw(context: inout GraphicsContext, size: CGSize) {
        let area = CGRect(x: 76, y: 16, width: max(1, size.width - 102), height: max(1, size.height - 70))
        let ink = Color(white: 0.16)
        let maximum = max(rates.max() ?? 0, 0.001)
        let scale = pow(10, floor(log10(maximum / 4)))
        let interval = ceil(maximum / (4 * scale)) * scale
        func label(_ string: String, _ size: CGFloat = 12) -> Text {
            Text(verbatim: string).font(.system(size: size)).foregroundColor(ink)
        }
        for i in 0...4 {
            let y = area.maxY - CGFloat(i) * area.height / 4
            let value = Double(i) * interval
            context.draw(label(String(format: "%.4g", value)), at: CGPoint(x: area.minX - 7, y: y), anchor: .trailing)
            var rule = Path()
            rule.move(to: CGPoint(x: area.minX, y: y))
            rule.addLine(to: CGPoint(x: area.maxX, y: y))
            context.stroke(rule, with: .color(Color(white: 0.89)), lineWidth: 0.8)
        }
        let width = area.width * binMS / (2 * windowMS)
        var bars = Path()
        let start = area.midX - CGFloat(rates.count) * width / 2
        bars.move(to: CGPoint(x: max(start, area.minX), y: area.maxY))
        for (i, rate) in rates.enumerated() {
            let y = area.maxY - rate / (4 * interval) * area.height
            let x = start + CGFloat(i) * width
            bars.addLine(to: CGPoint(x: max(x, area.minX), y: y))
            bars.addLine(to: CGPoint(x: min(x + width, area.maxX), y: y))
        }
        bars.addLine(to: CGPoint(x: min(area.maxX, start + CGFloat(rates.count) * width), y: area.maxY))
        bars.closeSubpath()
        context.fill(bars, with: .color(fill))
        var zero = Path()
        zero.move(to: CGPoint(x: area.midX, y: area.minY))
        zero.addLine(to: CGPoint(x: area.midX, y: area.maxY))
        context.stroke(zero, with: .color(Color(white: 0.42)), style: StrokeStyle(lineWidth: 1, dash: [5, 4]))

        var axes = Path()
        axes.move(to: CGPoint(x: area.minX, y: area.minY))
        axes.addLine(to: CGPoint(x: area.minX, y: area.maxY))
        axes.addLine(to: CGPoint(x: area.maxX, y: area.maxY))
        for tick in -2...2 {
            let x = area.midX + CGFloat(tick) * area.width / 4
            axes.move(to: CGPoint(x: x, y: area.maxY))
            axes.addLine(to: CGPoint(x: x, y: area.maxY + 4))
            context.draw(label((Double(tick) * windowMS / 2).formatted()),
                         at: CGPoint(x: x, y: area.maxY + 14))
        }
        context.stroke(axes, with: .color(ink), lineWidth: 1)
        context.draw(label(xLabel, 13), at: CGPoint(x: area.midX, y: area.maxY + 35))
        context.translateBy(x: 15, y: area.midY)
        context.rotate(by: .degrees(-90))
        context.draw(label(yLabel, min(13, (size.height - 30) / 13)), at: .zero)
    }
}

struct CorrelogramSaveButton: View {
    let figure: CorrelogramFigure?
    let name: String
    let inputs: [RecordingInput]
    let isCurrent: () -> Bool
    @State private var exportError: String?

    var body: some View {
        Button("Save…", action: save)
            .keyboardShortcut("s", modifiers: .command)
            .disabled(figure == nil)
            .alert("Couldn’t save the correlogram", isPresented: Binding(
                get: { exportError != nil }, set: { if !$0 { exportError = nil } }
            )) { Button("OK") { exportError = nil } } message: { Text(exportError ?? "") }
    }

    private func save() {
        guard let figure else { return }
        let panel = NSSavePanel()
        panel.title = "Save Correlogram"
        panel.allowedContentTypes = [.png]
        panel.isExtensionHidden = false
        panel.nameFieldStringValue = name + ".png"
        let picker = NSHostingView(rootView: FormatPicker { [weak panel] format in
            guard let panel, let type = UTType(filenameExtension: format.rawValue) else { return }
            let stem = (panel.nameFieldStringValue as NSString).deletingPathExtension
            panel.allowedContentTypes = [type]
            panel.nameFieldStringValue = stem + "." + format.rawValue
        })
        picker.frame.size = picker.fittingSize
        panel.accessoryView = picker
        panel.begin { result in
            guard result == .OK, let url = panel.url, isCurrent(),
                  let format = FigureExportFormat(rawValue: url.pathExtension.lowercased()) else { return }
            Task { @MainActor in
                do {
                    let data = try figure.export(format)
                    try await RecordingExport.write(data, to: url) { inputs + RecordingExport.openInputs }
                } catch { exportError = error.localizedDescription }
            }
        }
    }

    private struct FormatPicker: View {
        let select: (FigureExportFormat) -> Void
        @State private var format = FigureExportFormat.png

        var body: some View {
            Picker("Format", selection: $format) {
                ForEach([FigureExportFormat.png, .pdf, .svg]) { item in
                    Text(item.label).tag(item)
                }
            }
            .frame(width: 220).padding(.vertical, 8)
            .onChange(of: format) { _, value in select(value) }
        }
    }
}
