import AppKit
import SwiftUI

struct CrossCorrelogramView: View {
    @Bindable var model: CrossCorrelogramModel
    var close: () -> Void
    @ObservedObject private var addons = ViewerAddOns.shared

    var body: some View {
        HStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Recording").font(.headline)
                Text(model.session?.path(percentEncoded: false) ?? "Choose a session folder.")
                    .foregroundStyle(.secondary).lineLimit(3).truncationMode(.head)
                    .help(model.session?.path ?? "").textSelection(.enabled)
                Button("Choose Session…", action: chooseSession)
                HStack {
                    Picker("Probe", selection: $model.probe) {
                        Text("A").tag("A")
                        Text("B").tag("B")
                    }
                    .onChange(of: model.probe) { model.reload(plot: false) }
                    Button { model.reload(plot: false) } label: { Image(systemName: "arrow.clockwise") }
                        .help("Reload units").accessibilityLabel("Reload units")
                        .disabled(model.session == nil)
                }
                Divider()
                HStack {
                    Text("Unit pairs").font(.headline)
                    Spacer()
                    Text("\(model.units.count) units").foregroundStyle(.secondary)
                }
                Grid(alignment: .leading, verticalSpacing: 10) {
                    ForEach(0..<3) { index in
                        GridRow {
                            Text(index == 2 ? "Unit 3 (optional)" : "Unit \(index + 1)")
                            Picker("Unit \(index + 1)", selection: $model.selection[index]) {
                                if index == 2 || model.units.isEmpty { Text("None").tag(Int?.none) }
                                ForEach(model.units, id: \.self) { id in Text(String(id)).tag(Optional(id)) }
                            }
                            .labelsHidden().disabled(model.units.isEmpty)
                        }
                    }
                }
                Divider()
                Text("Timing").font(.headline)
                HStack {
                    VStack(alignment: .leading) {
                        Text("Bin (ms)")
                        TextField("Bin (ms)", text: $model.binMS)
                    }
                    VStack(alignment: .leading) {
                        Text("Window ± (ms)")
                        TextField("Window ± (ms)", text: $model.windowMS)
                    }
                }
                Spacer(minLength: 0)
                Button { model.reload(plot: true) } label: {
                    Text("Plot").frame(maxWidth: .infinity)
                }
                .keyboardShortcut(.defaultAction).disabled(model.units.count < 2)
            }
            .frame(width: 220).padding(20).disabled(model.busy)
            Divider()
            VStack(spacing: 0) {
                HStack {
                    Text("Correlogram").font(.headline)
                    Spacer()
                    let revision = model.revision
                    CorrelogramSaveButton(figure: model.plot.map { CorrelogramFigure(cross: $0) },
                                          name: "crosscorrelograms", inputs: model.plot?.recordingInputs ?? []) {
                        revision == model.revision && model.plot != nil
                    }
                }
                .padding()
                Divider()
                if let plot = model.plot {
                    GeometryReader { geometry in
                        ScrollView {
                            CorrelogramFigure(cross: plot)
                                .frame(height: max(geometry.size.height, CGFloat(plot.pairs.count) * 220 + 28))
                        }
                    }
                } else {
                    VStack(spacing: 12) {
                        if model.busy { ProgressView() }
                        Text(model.error ?? (model.busy ? "Loading…" : "Select two or three units, then choose Plot."))
                            .foregroundStyle(.secondary).multilineTextAlignment(.center)
                    }
                    .padding().frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            .background(.background)
        }
        .frame(minWidth: 790, minHeight: 585)
        .onChange(of: addons.isEnabled("ccg")) { _, installed in if !installed { close() } }
        .task(id: model.revision) { await model.run() }
    }

    private func chooseSession() {
        let panel = NSOpenPanel()
        panel.title = "Choose Session Folder"
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.directoryURL = model.session
        panel.begin { result in
            if result == .OK, let url = panel.url {
                model.session = url
                model.reload(plot: false)
            }
        }
    }
}
