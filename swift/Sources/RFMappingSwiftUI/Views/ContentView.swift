import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @Bindable var store: RFMappingStore
    @Bindable var pairingCoordinator: DocumentSyncRegistry
    let pairingWindowID: UUID
    let openFigureExporter: () -> Void
    let openRFMaps: ([URL]) -> Void
    @State private var inspectorWindow: NSWindow?
    @State private var showCompactSidebar = false

    var body: some View {
        viewerContent
        .preferredColorScheme(.light)
        .sheet(isPresented: $store.isShowingSettings) { ViewerSettingsView(store: store) }
        .onChange(of: store.inspectorRequest) { _, _ in showInspector() }
        .onDisappear { inspectorWindow?.close(); inspectorWindow = nil }
        .overlay {
            if store.isWaveformZoomed {
                WaveformZoomOverlay(store: store)
            } else if store.isLoadingData && !store.hasData {
                ZStack {
                    Rectangle()
                        .fill(.ultraThinMaterial)
                    ProgressView(store.loadingStage ?? "Opening RF mapping data…")
                        .padding(18)
                        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 10))
                }
            }
        }
        .fileImporter(
            isPresented: $store.isImporting,
            allowedContentTypes: UTType.rfMappingReadableTypes,
            allowsMultipleSelection: true
        ) { result in
            switch result {
            case .success(let urls):
                openRFMaps(urls)
            case .failure(let error):
                if (error as? CocoaError)?.code != .userCancelled {
                    store.errorMessage = error.localizedDescription
                }
            }
        }
        .fileExporter(
            isPresented: $store.isExporting,
            document: store.exportDocument,
            contentType: .rfCSV,
            defaultFilename: store.exportFilename
        ) { result in
            if case .failure(let error) = result {
                store.errorMessage = error.localizedDescription
            }
        }
        .alert(
            "RF Map Viewer",
            isPresented: Binding(
                get: { store.errorMessage != nil },
                set: { if !$0 { store.errorMessage = nil } }
            )
        ) {
            Button("OK") { store.errorMessage = nil }
        } message: {
            Text(store.errorMessage ?? "")
        }
        .onChange(of: hoverContext) { _, _ in
            store.clearHover()
        }
    }

    private func showInspector() {
        if let inspectorWindow {
            NativeDocumentWindows.shared.attachInspector(inspectorWindow, to: pairingWindowID)
            inspectorWindow.makeKeyAndOrderFront(nil)
            return
        }
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 460, height: 600),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.title = "Inspector — RF Map Viewer"
        window.isReleasedWhenClosed = false
        window.contentViewController = NSHostingController(rootView: RFInspectorView(store: store))
        window.center()
        NativeDocumentWindows.shared.attachInspector(window, to: pairingWindowID)
        window.makeKeyAndOrderFront(nil)
        inspectorWindow = window
    }

    private var viewerContent: some View {
        GeometryReader { geometry in
            if geometry.size.width >= 1060 {
                HStack(spacing: 0) {
                    sidebar
                    Divider()
                    mainContent
                }
            } else {
                VStack(alignment: .leading, spacing: 0) {
                    Button { showCompactSidebar.toggle() } label: {
                        Label("Sidebar", systemImage: "sidebar.left")
                    }
                    .padding(6)
                    .popover(isPresented: $showCompactSidebar) {
                        sidebar.frame(height: min(660, geometry.size.height - 30))
                    }
                    mainContent
                }
            }
        }
    }

    private var sidebar: some View {
        SidebarView(store: store, pairingCoordinator: pairingCoordinator,
                    pairingWindowID: pairingWindowID, openFigureExporter: openFigureExporter)
            .frame(width: 318)
    }

    private var hoverContext: HoverContext {
        HoverContext(
            dataPath: store.data?.url.path,
            unitIndex: store.unitIndex,
            valueMode: store.valueMode,
            rangeStartMS: store.rangeStartMS,
            rangeEndMS: store.rangeEndMS,
            plotRangeStartMS: store.plotRangeStartMS,
            plotRangeEndMS: store.plotRangeEndMS,
            flipY: store.flipY,
            palette: store.palette,
            polarRadiusMode: store.polarRadiusMode,
            spatialPlotFormat: store.spatialPlotFormat,
            delayRGBMode: store.delayRGBMode,
            responseFloor: store.responseFloor,
            xBins: store.xBins,
            yBins: store.yBins,
            timeResolutionMS: store.timeResolutionMS,
            smoothRadius: store.smoothRadius,
            selectedTab: store.selectedTab
        )
    }

    @ViewBuilder
    private var mainContent: some View {
        if store.isAwaitingStartupDocument {
            ProgressView("Opening RF mapping data…")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if store.hasData {
            VStack(spacing: 0) {
                HeaderView(store: store)
                Divider()
                ViewThatFits(in: .horizontal) {
                    PlotControlBar(store: store)
                    ScrollView(.horizontal) { PlotControlBar(store: store).fixedSize(horizontal: true, vertical: false) }
                        .fixedSize(horizontal: false, vertical: true)
                }
                Divider()
                if store.hasSelectedUnit {
                    PlotTabsView(store: store)
                } else if store.isSelectedUnitLoading {
                    ProgressView("Loading selected unit…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    unavailableUnitContent
                }
                if let stage = store.loadingStage {
                    HStack(spacing: 10) {
                        Spacer()
                        Text(stage).font(.caption)
                        ProgressView().controlSize(.small)
                    }.padding(8)
                }
                if let data = store.data, data.isIndexed, !store.isUnitCacheComplete {
                    HStack(spacing: 10) {
                        Spacer()
                        if let message = store.unitCacheError {
                            Text(message).font(.caption).lineLimit(2)
                            Button("Retry") { store.retryUnitCaching() }
                        } else {
                            Text("Cached \(store.cachedUnitCount) / \(data.nUnits) units").font(.caption)
                            ProgressView(value: Double(store.cachedUnitCount), total: Double(data.nUnits))
                                .frame(width: 120)
                        }
                    }
                    .padding(8)
                }
            }
        } else {
            ContentUnavailableView {
                Label("RF Map Viewer", systemImage: "waveform.path.ecg.rectangle")
            } description: {
                Text("Open an RF mapping .rfmap or JSON file to begin.")
            } actions: {
                Button("Open RF Map") { store.isImporting = true }
                    .keyboardShortcut("o", modifiers: [.command])
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    @ViewBuilder
    private var unavailableUnitContent: some View {
        switch store.unitUnavailableReason {
        case .some(.noQualityVisibleUnits(let total)):
            unavailableUnitView(
                title: "No visible units",
                systemImage: "line.3.horizontal.decrease.circle",
                description: "0/\(total) units pass the zero-spike RF-bin filter for the current RF sum window. Change the RF sum range, threshold, or filter setting."
            )
        case .some(.qualityFiltered(let unitID)):
            unavailableUnitView(
                title: "Unit hidden by RF-bin filter",
                systemImage: "line.3.horizontal.decrease.circle",
                description: "Cluster \(unitID) is present in this file but does not pass its current zero-spike RF-bin filter. It can remain in the paired union when another window still shows it."
            )
        case .some(.noADNVisibleUnits):
            unavailableUnitView(
                title: "No visible \(store.roiName) units",
                systemImage: "line.3.horizontal.decrease.circle",
                description: "No saved \(store.roiName) units pass the current RF-bin filter. Annotate ROI units or turn off Only \(store.roiName)."
            )
        case .some(.adnFiltered(let unitID)):
            unavailableUnitView(
                title: "Unit outside \(store.roiName) selection",
                systemImage: "line.3.horizontal.decrease.circle",
                description: "Cluster \(unitID) is not in this probe’s saved \(store.roiName) selection. Turn off Only \(store.roiName) to show it."
            )
        case .some(.noProbeVisibleUnits):
            unavailableUnitView(
                title: "No units in Probe selection",
                systemImage: "scope",
                description: "The current Probe region excludes every quality-visible unit. Clear or change the Probe selection to continue."
            )
        case .some(.probeFiltered(let unitID)):
            unavailableUnitView(
                title: "Unit outside Probe selection",
                systemImage: "scope",
                description: "Cluster \(unitID) is present and quality-visible in this file, but is outside the current Probe region."
            )
        case .some(.pairedMissing(let unitID)):
            unavailableUnitView(
                title: "Unit not available",
                systemImage: "waveform.slash",
                description: "Cluster \(unitID) is part of the paired unit-ID union but is not present in this file. Use Previous/Next Unit to continue through the shared union."
            )
        case .some(.noSelection), .none:
            unavailableUnitView(
                title: "No unit selected",
                systemImage: "waveform.slash",
                description: "Choose a visible unit or adjust the current unit filters."
            )
        }
    }

    private func unavailableUnitView(
        title: String,
        systemImage: String,
        description: String
    ) -> some View {
        ContentUnavailableView {
            Label(title, systemImage: systemImage)
        } description: {
            Text(description)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct HoverContext: Hashable {
    let dataPath: String?
    let unitIndex: Int
    let valueMode: ResponseValueMode
    let rangeStartMS: Double
    let rangeEndMS: Double
    let plotRangeStartMS: Double
    let plotRangeEndMS: Double
    let flipY: Bool
    let palette: RFPalette
    let polarRadiusMode: PolarRadiusMode
    let spatialPlotFormat: SpatialPlotFormat
    let delayRGBMode: DelayRGBMode
    let responseFloor: Double
    let xBins: Int
    let yBins: Int
    let timeResolutionMS: Double
    let smoothRadius: Int
    let selectedTab: PlotTab
}

private struct HeaderView: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(store.headerTitle)
                .font(.system(size: 17, weight: .semibold))
            Text(store.statusText)
                .font(.callout)
                .foregroundStyle(.secondary)
                .lineLimit(2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
    }
}

private struct PlotControlBar: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 12) {
                LabeledContent("Value") {
                    Picker("Value", selection: Binding(
                        get: { store.valueMode },
                        set: { store.setValueMode($0) }
                    )) {
                        ForEach(ResponseValueMode.allCases) { mode in
                            Text(mode.rawValue)
                                .tag(mode)
                                .disabled(mode == .meanFiringRate && store.data?.supportsMeanFiringRate != true)
                        }
                    }
                    .labelsHidden()
                    .frame(width: 190)
                }

                Divider().frame(height: 24)

                compactTimeControl(
                    title: "Time resolution",
                    normalizedValue: Binding(
                        get: { store.timeResolutionMS },
                        set: { store.timeResolutionMS = $0; store.timelineRangeAnchor = nil; store.normalizeControls() }
                    ),
                    range: store.baseBinMS()...store.totalTimeMS(),
                    step: store.baseBinMS()
                )

                Divider().frame(height: 24)

                Toggle("Polar layout", isOn: Binding(
                    get: { store.spatialPlotFormat == .polar },
                    set: { store.spatialPlotFormat = $0 ? .polar : .rectangular }
                ))
                .toggleStyle(.switch)
                .help("Off: rectangular spatial maps. On: polar spatial maps.")

                Spacer(minLength: 0)
            }

            Group {
            switch store.selectedTab {
            case .rf:
                HStack(spacing: 8) {
                    Toggle("A − B (-)", isOn: Binding(
                        get: { store.rfSubtractEnabled }, set: store.setRFSubtractEnabled
                    ))
                    .toggleStyle(.button)
                    Text(store.rfSubtractEnabled ? "A (ms)" : "RF sum (ms)")
                        .foregroundStyle(.secondary)
                    compactTimeControl(
                        title: "Start",
                        normalizedValue: Binding(
                            get: { store.plotRangeStartMS },
                            set: { store.plotRangeStartMS = $0; store.normalizePlotTimeRange() }
                        ),
                        range: store.timeAxisStartMS()...store.timeAxisEndMS(),
                        step: store.baseBinMS(),
                        showTitle: false,
                        showUnit: false
                    )
                    Text("to").foregroundStyle(.secondary)
                    compactTimeControl(
                        title: "End",
                        normalizedValue: Binding(
                            get: { store.plotRangeEndMS },
                            set: { store.plotRangeEndMS = $0; store.normalizePlotTimeRange() }
                        ),
                        range: store.timeAxisStartMS()...store.timeAxisEndMS(),
                        step: store.baseBinMS(),
                        showTitle: false,
                        showUnit: false
                    )
                    if store.rfSubtractEnabled {
                        Text("− B")
                        compactTimeControl(
                            title: "B start", normalizedValue: Binding(
                                get: { store.subtractRangeStartMS },
                                set: { store.subtractRangeStartMS = $0; store.normalizePlotTimeRange() }
                            ), range: store.timeAxisStartMS()...store.timeAxisEndMS(),
                            step: store.baseBinMS(), showTitle: false, showUnit: false
                        )
                        Text("to").foregroundStyle(.secondary)
                        compactTimeControl(
                            title: "B end", normalizedValue: Binding(
                                get: { store.subtractRangeEndMS },
                                set: { store.subtractRangeEndMS = $0; store.normalizePlotTimeRange() }
                            ), range: store.timeAxisStartMS()...store.timeAxisEndMS(),
                            step: store.baseBinMS(), showTitle: false, showUnit: false
                        )
                    }
                    Button("Reset") { store.resetPlotRangeToDefault() }
                        .help("Restore saved timing defaults for the active mode")
                    Text("Timeline: full axis")
                        .font(.caption)
                        .foregroundStyle(.tertiary)
                    Spacer(minLength: 0)
                }
            case .results:
                HStack {
                    Picker("Saved detection", selection: $store.resultsMode) {
                        ForEach([RFOverlayMode.twoD, .oneD, .both]) { Text($0.rawValue).tag($0) }
                    }
                    Picker("Polarity", selection: $store.resultsPolarity) {
                        ForEach(RFResultPolarity.allCases) { Text($0.rawValue).tag($0) }
                    }
                    Text(store.savedResultStatus).font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Reload") { Task { await store.reloadDocument() } }
                        .disabled(store.isLoadingData)
                    Button("Inspector…") { store.inspectorRequest += 1 }
                }
            case .delayRGB:
                HStack(spacing: 8) {
                    Toggle("RGB composite", isOn: Binding(
                        get: { store.delayRGBMode == .rgb },
                        set: { store.delayRGBMode = $0 ? .rgb : .delay }
                    ))
                    .toggleStyle(.switch)
                    .help("Off: delay only. On: RGB response/delay/entropy composite.")
                    Text("Off: Delay   On: RGB")
                        .font(.caption)
                        .foregroundStyle(.tertiary)
                    Spacer(minLength: 0)
                }
            case .timeline:
                HStack(spacing: 8) {
                    Text("Timeline always shows the full time axis")
                        .foregroundStyle(.secondary)
                    Button("Clear selection") { store.clearTimelineSelection() }
                        .disabled(!store.hasTimeSelection)
                    Spacer(minLength: 0)
                }
            }
            }.frame(height: 28)
        }
        .controlSize(.small)
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(.bar)
    }

    private func compactTimeControl(
        title: String,
        normalizedValue: Binding<Double>,
        range: ClosedRange<Double>,
        step: Double,
        showTitle: Bool = true,
        showUnit: Bool = true
    ) -> some View {
        HStack(spacing: 4) {
            if showTitle {
                Text(title).foregroundStyle(.secondary)
            }
            TextField(title, value: normalizedValue, format: .number.precision(.fractionLength(0...3)))
                .multilineTextAlignment(.trailing)
                .frame(width: 58)
                .onSubmit {
                    if title == "Start" || title == "End" {
                        store.normalizePlotTimeRange()
                    } else {
                        store.timelineRangeAnchor = nil
                        store.normalizeControls()
                    }
                }
            if showUnit {
                Text("ms").foregroundStyle(.secondary)
            }
            Stepper(title, value: normalizedValue, in: range, step: step)
                .labelsHidden()
        }
    }
}

private struct PlotTabsView: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        VStack(spacing: 0) {
            Picker("View", selection: $store.selectedTab) {
                ForEach(store.visibleTabs) { tab in
                    Text(tab.rawValue).tag(tab)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .padding([.horizontal, .top], 12)
            .padding(.bottom, 8)

            Group {
                switch store.selectedTab {
                case .rf, .results:
                    GeometryReader { geometry in
                    let stacked = store.isTuningExpanded && (store.displayDefaults.tuningLayout == .stacked || geometry.size.width < 780)
                    let layout = stacked ? AnyLayout(VStackLayout(spacing: 0)) : AnyLayout(HStackLayout(spacing: 0))
                    layout {
                        Group {
                            if store.spatialPlotFormat == .polar {
                                PolarMapView(store: store, kind: store.selectedTab == .results ? .results : .rf)
                            } else {
                                HeatmapView(store: store, kind: store.selectedTab == .results ? .results : .rf)
                            }
                        }
                        .frame(minWidth: 460, maxWidth: .infinity, maxHeight: .infinity)
                        if store.displayDefaults.showTuning {
                            if store.isTuningExpanded {
                                HDTuningCompanionView(store: store)
                                    .frame(minWidth: stacked ? 460 : 260,
                                           maxWidth: stacked ? .infinity : 420,
                                           minHeight: stacked ? 240 : 0,
                                           maxHeight: .infinity)
                            } else {
                                Button { store.tuningExpanded = true } label: {
                                    Label("HD tuning", systemImage: "sidebar.right")
                                }
                                .padding(8)
                            }
                        }
                    }
                    }
                case .delayRGB:
                    if store.delayRGBMode == .rgb {
                        RGBMapView(store: store)
                    } else if store.spatialPlotFormat == .polar {
                        PolarMapView(store: store, kind: .delay)
                    } else {
                        HeatmapView(store: store, kind: .delay)
                    }
                case .timeline:
                    TimelineView(store: store)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}
