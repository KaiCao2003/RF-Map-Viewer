import AppKit
import SwiftUI

struct ROIEditorView: View {
    @Bindable var model: ROIEditorModel
    let changeName: () -> Void
    let close: () -> Void
    @ObservedObject private var addons = ViewerAddOns.shared
    @State private var unitID = ""
    @FocusState private var editingUnit: Bool

    var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text(model.name).font(.title2.weight(.semibold)).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Button("Change…", action: changeName).accessibilityLabel("Change ROI")
                }
                Text(model.url.path).font(.caption).lineLimit(2).truncationMode(.head)
                    .foregroundStyle(.secondary).help(model.url.path)
                Divider()
                Text("HD cell class").font(.headline)
                ForEach([0, 1, 2, 3, -1], id: \.self) { value in
                    Toggle(isOn: Binding(get: { !model.hiddenClasses.contains(value) }, set: { visible in
                        if visible { model.hiddenClasses.remove(value) } else { model.hiddenClasses.insert(value) }
                    })) {
                        HStack {
                            Circle().fill(classColor(value)).frame(width: 10, height: 10)
                            Text(value < 0 ? "Unknown" : "Class \(value)")
                        }
                    }
                }
                Divider()
                Text("\(model.selected.count) selected · \(model.geometry.probeName)").font(.headline)
                Text("Showing \(model.visible.count) of \(model.geometry.positionedUnits.count) units")
                    .font(.callout).foregroundStyle(.secondary)
                HStack {
                    TextField("Unit ID", text: $unitID).focused($editingUnit).onSubmit(toggleUnit)
                    Button("Toggle", action: toggleUnit).disabled(unitID.isEmpty)
                }
                ScrollView {
                    Text(model.selected.sorted().map(String.init).joined(separator: ", "))
                        .monospacedDigit().textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading).padding(8)
                }
                .frame(minHeight: 40)
                .background(.background, in: RoundedRectangle(cornerRadius: 6))
                HStack {
                    Button("Undo", action: model.undo)
                        .keyboardShortcut(editingUnit ? nil : KeyboardShortcut("z", modifiers: .command))
                        .disabled(!model.canUndo)
                    Spacer()
                    Button("Clear Selection", action: model.clear).disabled(model.selected.isEmpty && model.contours.isEmpty)
                }
                Button {
                    do { try model.save() } catch { NSApp.presentError(error) }
                } label: {
                    Text("Save ROI").frame(maxWidth: .infinity)
                }
                .keyboardShortcut("s", modifiers: .command)
                .buttonStyle(.borderedProminent)
            }
            .frame(width: 224).padding(18)
            Divider()
            VStack(spacing: 0) {
                HStack {
                    Text("Drag a loop around units to add them.").foregroundStyle(.secondary)
                    Spacer()
                    Button { model.depth = max(1, model.depth / 2) } label: { Image(systemName: "minus") }
                        .disabled(model.depth <= 1).accessibilityLabel("Zoom out")
                    Text("Depth \(Int(model.depth))×").monospacedDigit()
                    Button { model.depth = min(8, model.depth * 2) } label: { Image(systemName: "plus") }
                        .disabled(model.depth >= 8).accessibilityLabel("Zoom in")
                }
                .padding(14)
                Divider()
                ROIProbeCanvas(model: model).onTapGesture { editingUnit = false }
                Divider()
                HStack {
                    Text(model.message).lineLimit(1)
                    Spacer()
                    if model.dirty { Text("Unsaved changes").fontWeight(.medium) }
                }
                .font(.callout).padding(12).frame(minHeight: 40)
            }
        }
        .frame(minWidth: 785, minHeight: 600)
        .onChange(of: addons.isEnabled("roi")) { _, enabled in if !enabled { close() } }
    }

    private func toggleUnit() {
        guard let id = Int(unitID.trimmingCharacters(in: .whitespaces)) else {
            model.message = "Enter a visible unit ID from this probe."
            return
        }
        model.toggle(id)
        unitID = ""
    }
}

private func classColor(_ value: Int) -> Color {
    let hex: Int
    switch value {
    case 0: hex = 0x475467
    case 1: hex = 0x805B00
    case 2: hex = 0x08783F
    case 3: hex = 0x185DA8
    default: hex = 0x8064A2
    }
    return Color(red: Double(hex >> 16) / 255, green: Double((hex >> 8) & 255) / 255, blue: Double(hex & 255) / 255)
}

private struct ROIProbeCanvas: View {
    let model: ROIEditorModel
    @State private var lasso: [CGPoint] = []
    @State private var hover: ProbeUnitPosition?

    var body: some View {
        GeometryReader { viewport in
            let size = CGSize(width: viewport.size.width, height: (viewport.size.height - 76) * model.depth + 76)
            let transform = ProbeDisplayTransform(annotation: model.geometry, size: size)
            let units = model.visible
            ScrollView(.vertical) {
                Canvas { context, _ in
                    draw(context: &context, transform: transform, units: units)
                }
                .frame(width: size.width, height: size.height)
                .background(Color.white)
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 2)
                    .onChanged { value in
                        hover = nil
                        if lasso.isEmpty { lasso.append(transform.position(at: value.startLocation)) }
                        lasso.append(transform.position(at: value.location))
                    }
                    .onEnded { value in
                        lasso.append(transform.position(at: value.location))
                        model.include(lasso)
                        lasso.removeAll()
                    }
                )
                .onContinuousHover { phase in
                    guard case .active(let point) = phase, lasso.isEmpty else { hover = nil; return }
                    var closest: ProbeUnitPosition?
                    var radius = 12.0
                    for unit in units {
                        guard let xy = unit.position else { continue }
                        let p = transform.point(x: xy.x, y: xy.y)
                        let distance = hypot(point.x - p.x, point.y - p.y)
                        if distance < radius { closest = unit; radius = distance }
                    }
                    hover = closest
                }
                .overlay(alignment: .topLeading) {
                    if let hover, let xy = hover.position {
                        let p = transform.point(x: xy.x, y: xy.y)
                        Text("Unit \(hover.unitID) · \(xy.x.formatted()) µm, \(xy.y.formatted()) µm")
                            .font(.callout).foregroundStyle(.black).padding(7)
                            .background(.white, in: RoundedRectangle(cornerRadius: 6))
                            .shadow(color: .black.opacity(0.18), radius: 3, y: 1)
                            .offset(x: max(4, min(size.width - 270, p.x + 12)), y: max(4, p.y - 32))
                            .allowsHitTesting(false)
                    }
                }
                .accessibilityLabel("Probe positions. Enter a visible unit ID to toggle it in the selection.")
            }
            .onChange(of: model.hiddenClasses) { hover = nil; lasso = [] }
            .onChange(of: model.url) { hover = nil; lasso = [] }
            .onChange(of: model.depth) { hover = nil; lasso = [] }
        }
        .background(Color.white)
    }

    private func draw(context: inout GraphicsContext, transform: ProbeDisplayTransform, units: [ProbeUnitPosition]) {
        let rect = transform.plotRect
        let ink = Color(white: 0.14)
        func label(_ value: String) -> Text {
            Text(verbatim: value).font(.system(size: 12)).foregroundColor(ink)
        }
        if model.geometry.channels.isEmpty && model.geometry.positionedUnits.isEmpty {
            context.draw(label("No finite unit positions"), at: CGPoint(x: rect.midX, y: rect.midY))
            return
        }
        var axes = Path()
        axes.move(to: CGPoint(x: rect.minX, y: rect.minY))
        axes.addLine(to: CGPoint(x: rect.minX, y: rect.maxY))
        axes.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        for i in 0...5 {
            let y = rect.minY + rect.height * CGFloat(i) / 5
            let value = transform.position(at: CGPoint(x: rect.minX, y: y)).y
            axes.move(to: CGPoint(x: rect.minX, y: y))
            axes.addLine(to: CGPoint(x: rect.minX - 4, y: y))
            context.draw(label(String(format: "%.5g", value)), at: CGPoint(x: rect.minX - 8, y: y), anchor: .trailing)
        }
        for i in 0...4 {
            let x = rect.minX + rect.width * CGFloat(i) / 4
            let value = transform.position(at: CGPoint(x: x, y: rect.maxY)).x
            axes.move(to: CGPoint(x: x, y: rect.maxY))
            axes.addLine(to: CGPoint(x: x, y: rect.maxY + 4))
            context.draw(label(String(format: "%.5g", value)), at: CGPoint(x: x, y: rect.maxY + 14))
        }
        context.stroke(axes, with: .color(ink), lineWidth: 1)
        context.draw(label("x (µm)"), at: CGPoint(x: rect.midX, y: rect.maxY + 32))
        var vertical = context
        vertical.translateBy(x: 13, y: rect.midY)
        vertical.rotate(by: .degrees(-90))
        vertical.draw(label("y (µm) · larger = shallower"), at: .zero)
        for channel in model.geometry.channels {
            let p = transform.point(x: channel.xMicrometers, y: channel.yMicrometers)
            context.fill(Path(CGRect(x: p.x - 2, y: p.y - 2, width: 4, height: 4)), with: .color(Color(white: 0.83)))
        }
        for unit in units {
            guard let xy = unit.position else { continue }
            let p = transform.point(x: xy.x, y: xy.y)
            let circle = Path(ellipseIn: CGRect(x: p.x - 4.5, y: p.y - 4.5, width: 9, height: 9))
            context.fill(circle, with: .color(classColor(model.classes[unit.unitID] ?? -1)))
            if model.selected.contains(unit.unitID) {
                context.stroke(Path(ellipseIn: CGRect(x: p.x - 7, y: p.y - 7, width: 14, height: 14)),
                               with: .color(.orange), lineWidth: 2.5)
            }
        }
        for contour in model.contours + [lasso] where !contour.isEmpty {
            var path = Path()
            path.addLines(contour.map { transform.point(x: $0.x, y: $0.y) })
            if contour != lasso { path.closeSubpath() }
            context.stroke(path, with: .color(Color(red: 0.86, green: 0.35, blue: 0)), style: StrokeStyle(lineWidth: 1.7, dash: [5, 3]))
        }
    }
}
