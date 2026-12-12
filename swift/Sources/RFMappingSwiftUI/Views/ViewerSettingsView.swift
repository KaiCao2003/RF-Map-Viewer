import SwiftUI

struct ViewerSettingsView: View {
    private let store: RFMappingStore
    @State private var draft: ViewerSettingsDraft
    @State private var autoUpdate = DesktopUpdates.shared.enabled
    @State private var syncSettings = DocumentSyncRegistry.shared.settings
    @ObservedObject private var updates = DesktopUpdates.shared
    @Environment(\.dismiss) private var dismiss

    init(store: RFMappingStore) {
        self.store = store
        _draft = State(initialValue: store.settingsDraft)
    }

    var body: some View {
        VStack(spacing: 0) {
            Text("Viewer Settings").font(.title2).padding()
            TabView {
                general.tabItem { Text("General") }
                rf.tabItem { Text("RF Map") }
                waveform.tabItem { Text("Waveform") }
                tuning.tabItem { Text("Tuning Curve") }
                WindowSyncSettingsView(settings: $syncSettings).tabItem { Text("Sync") }
                paths.tabItem { Text("Paths") }
            }
            .padding(.horizontal)
            Divider()
            HStack {
                if let error = draft.validationError(maximumThreshold: store.rfZeroBinThresholdEditMaximum) {
                    Text(error).foregroundStyle(.red).font(.caption)
                }
                Spacer()
                Button("Cancel", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Save Defaults") {
                    if syncSettings != DocumentSyncRegistry.shared.settings {
                        DocumentSyncRegistry.shared.save(syncSettings, from: store)
                    }
                    if draft != store.settingsDraft { store.saveSettings(draft) }
                    if autoUpdate != updates.enabled { updates.enabled = autoUpdate }
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
                .disabled(draft.validationError(maximumThreshold: store.rfZeroBinThresholdEditMaximum) != nil)
            }.padding()
        }
        .frame(width: 650, height: 610)
        .background(Color(nsColor: .windowBackgroundColor))
        .preferredColorScheme(.light)
    }

    private var general: some View {
        Form {
            Picker("Open RF maps in", selection: $draft.openInTabs) {
                Text("Window").tag(false)
                Text("Tab").tag(true)
            }
            if updates.available {
                Section("Software updates") {
                    Toggle("Auto Update", isOn: $autoUpdate)
                    Button(updates.checkLabel) { updates.check(manual: true) }
                }
            }
            Section("Companion views") {
                Toggle("Probe layout", isOn: $draft.display.showProbe)
                Toggle("Unit info on hover", isOn: $draft.display.showProbeUnitInfo)
                Toggle("Auto-load probe layout", isOn: $draft.display.autoLoadProbe)
                Toggle("HD tuning curve", isOn: $draft.display.showTuning)
                Toggle("Auto-load tuning curve", isOn: $draft.display.autoLoadTuning)
            }
            Section("Visible tabs") {
                ForEach(PlotTab.allCases) { tab in
                    Toggle(tab.rawValue, isOn: Binding(
                        get: { draft.visibleTabs.contains(tab) },
                        set: { draft.setVisible(tab, $0) }
                    ))
                    .disabled(draft.visibleTabs.count == 1 && draft.visibleTabs.contains(tab))
                }
                Picker("Initial tab", selection: $draft.display.initialTab) {
                    ForEach(draft.visibleTabs) { Text($0.rawValue).tag($0) }
                }
            }
        }.formStyle(.grouped)
    }

    private var rf: some View {
        Form {
            Section("RF windows (ms)") {
                Picker("Mode", selection: $draft.timing.subtract) {
                    Text("Sum").tag(false)
                    Text("A − B").tag(true)
                }.pickerStyle(.segmented)
                timeRange("Sum", start: $draft.timing.sumStart, end: $draft.timing.sumEnd)
                timeRange("Window A", start: $draft.timing.aStart, end: $draft.timing.aEnd)
                timeRange("Window B", start: $draft.timing.bStart, end: $draft.timing.bEnd)
                Text("These windows apply to the RF map. The timeline keeps its own range.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("Unit filter") {
                Toggle("Filter units with zero-spike bins", isOn: $draft.filterUnits)
                TextField("Zero-bin threshold", value: $draft.zeroBinThreshold, format: .number)
                Text("Hide units with at least this many zero-spike spatial bins in the RF window.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section("Display") {
                Picker("Value", selection: $draft.display.valueMode) {
                    ForEach(ResponseValueMode.allCases) { Text($0.rawValue).tag($0) }
                }
                TextField("Time bin (ms)", value: $draft.display.timeResolutionMS, format: .number)
                TextField("X bins", value: $draft.display.xBins, format: .number)
                TextField("Y bins", value: $draft.display.yBins, format: .number)
                Text("Use 0 to keep each file’s native bins. Files without presentation counts use spike counts.")
                    .font(.caption).foregroundStyle(.secondary)
                Stepper("Spatial smoothing  \(draft.display.smoothRadius)", value: $draft.display.smoothRadius, in: 0...3)
                Picker("Palette", selection: $draft.display.palette) {
                    ForEach(RFPalette.allCases) { Text($0.rawValue).tag($0) }
                }
                Picker("Layout", selection: $draft.display.spatialFormat) {
                    ForEach(SpatialPlotFormat.allCases) { Text($0.rawValue).tag($0) }
                }
                Picker("Polar radius", selection: $draft.display.polarRadius) {
                    ForEach(PolarRadiusMode.allCases) { Text($0.rawValue).tag($0) }
                }
                Toggle("Flip Y", isOn: $draft.display.flipY)
                Toggle("RGB composite", isOn: Binding(get: { draft.display.delayRGBMode == .rgb }, set: { draft.display.delayRGBMode = $0 ? .rgb : .delay }))
            }
            Section("Saved RF overlay") {
                Toggle("RF overlap", isOn: $draft.display.overlayEnabled)
                ForEach(RFOverlayLayer.allCases) { layer in
                    Toggle(layer.title, isOn: Binding(
                        get: { draft.display.overlayLayers.contains(layer) },
                        set: { enabled in
                            if enabled { draft.display.overlayLayers.insert(layer) }
                            else { draft.display.overlayLayers.remove(layer) }
                        }
                    ))
                }
                Picker("Border style", selection: $draft.display.overlayBorderStyle) {
                    ForEach(RFOverlayBorderStyle.allCases, id: \.self) { Text($0.rawValue).tag($0) }
                }
                TextField("Border width (pt)", value: $draft.display.overlayWidth, format: .number)
                TextField("Excitatory 2D color (#RRGGBB)", text: $draft.display.overlay2DColor)
                TextField("Excitatory 1D color (#RRGGBB)", text: $draft.display.overlay1DColor)
                TextField("Excitatory overlap color (#RRGGBB)", text: $draft.display.overlayIntersectionColor)
                TextField("Inhibitory 2D color (#RRGGBB)", text: $draft.display.overlayInhibitory2DColor)
                TextField("Inhibitory 1D color (#RRGGBB)", text: $draft.display.overlayInhibitory1DColor)
                TextField("Inhibitory overlap color (#RRGGBB)", text: $draft.display.overlayInhibitoryIntersectionColor)
            }
        }.formStyle(.grouped)
    }

    private func timeRange(_ title: String, start: Binding<Double>, end: Binding<Double>) -> some View {
        LabeledContent(title) {
            TextField("Start", value: start, format: .number)
                .labelsHidden().accessibilityLabel("\(title) start in milliseconds")
            Text("to").foregroundStyle(.secondary)
            TextField("End", value: end, format: .number)
                .labelsHidden().accessibilityLabel("\(title) end in milliseconds")
        }.textFieldStyle(.roundedBorder)
    }

    private var paths: some View {
        let source = store.data?.url ?? URL(fileURLWithPath: "/regular/regular_261019_1.rfmap")
        return Form {
            Section("Saved result paths") {
                TextField("Kind-directory pattern", text: $draft.display.rfResultLayoutPattern)
                    .font(.system(.body, design: .monospaced))
                Text("Matches the directory and RF filename, for example regular/regular_261019_1. Matching sources use rf_2d_ext.npz and the other short result names.")
                    .font(.caption).foregroundStyle(.secondary)
                Button("Use default pattern") {
                    draft.display.rfResultLayoutPattern = SavedRFResult.defaultLayoutPattern
                }
            }
            Section(store.data == nil ? "Example" : "Current RF file") {
                Text(source.path).textSelection(.enabled)
                ForEach(RFOverlayLayer.allCases) { layer in
                    if let url = try? SavedRFResult.resultURL(
                        source: source, dimension: layer.dimension, polarity: layer.polarity.rawValue,
                        layoutPattern: draft.display.rfResultLayoutPattern
                    ) {
                        LabeledContent(layer.title, value: url.lastPathComponent)
                            .textSelection(.enabled).help(url.path)
                    }
                }
            }
        }.formStyle(.grouped)
    }

    private var waveform: some View {
        Form {
            Toggle("Local average waveform", isOn: $draft.showWaveform)
            Picker("Channels", selection: $draft.waveformChannels) {
                ForEach(WaveformChannelMode.allCases) { mode in Text(mode.rawValue).tag(mode) }
            }
        }.formStyle(.grouped)
    }

    private var tuning: some View {
        Form {
            TextField("Tuning session", value: $draft.tuningSession, format: .number)
            Picker("Plot", selection: $draft.display.tuningStyle) {
                ForEach(TuningPlotStyle.allCases) { Text($0.rawValue).tag($0) }
            }
            Picker("Layout", selection: $draft.display.tuningLayout) {
                ForEach(TuningPaneLayout.allCases) { Text($0.rawValue).tag($0) }
            }
            TextField("HD bins (divisors of 180)", value: $draft.display.tuningBins, format: .number)
            Toggle("Smooth tuning curve", isOn: $draft.display.tuningSmoothing)
            TextField("Gaussian σ (degrees)", value: $draft.display.tuningSigmaDegrees, format: .number)
                .disabled(!draft.display.tuningSmoothing)
            Toggle("Shared 0–peak Hz scale", isOn: $draft.display.tuningSharedScale)
        }.formStyle(.grouped)
    }
}

struct RFInspectorView: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        TabView {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Text("Unit").font(.headline)
                    Text(store.unitStatsText)
                    Text("Response").font(.headline)
                    Text(store.displayedCellText).font(.system(.body, design: .monospaced))
                }.frame(maxWidth: .infinity, alignment: .leading).padding()
            }.tabItem { Text("Selection") }
            ScrollView {
                SavedRFResultInspectorView(
                    source: store.data, unitID: store.selectedUnitID,
                    results: store.savedResults, errors: store.savedResultErrors,
                    layers: store.inspectorResultLayers
                )
            }.tabItem { Text("Saved results") }
        }
        .textSelection(.enabled)
        .padding(12)
        .frame(minWidth: 360, minHeight: 420)
        .preferredColorScheme(.light)
    }
}
