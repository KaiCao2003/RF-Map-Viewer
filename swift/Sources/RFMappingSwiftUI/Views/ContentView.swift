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
    @State private var sidebarVisible = true

    var body: some View {
        viewerContent
        .preferredColorScheme(.light)
        .sheet(isPresented: $store.isShowingSettings) { ViewerSettingsView(store: store) }
        .sheet(isPresented: Binding(
            get: { pairingCoordinator.pickerDocument == pairingWindowID },
            set: { if !$0 { pairingCoordinator.pickerDocument = nil } }
        )) {
            DocumentSyncSheet(registry: pairingCoordinator, windowID: pairingWindowID)
        }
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
            let narrow = geometry.size.width < 970
            let pinned = !narrow && sidebarVisible && store.hasData
            let contentWidth = geometry.size.width - (pinned ? 301 : 0)
            VStack(spacing: 0) {
                if store.hasData {
                    DocumentToolbar(
                        store: store, registry: pairingCoordinator, windowID: pairingWindowID,
                        compact: geometry.size.width < 910,
                        toggleSidebar: {
                            if narrow { showCompactSidebar.toggle() }
                            else { sidebarVisible.toggle() }
                        }, openOutput: openFigureExporter, sidebarPresented: $showCompactSidebar
                    )
                    Divider()
                }
                HStack(spacing: 0) {
                    if pinned {
                        SidebarView(store: store, registry: pairingCoordinator, windowID: pairingWindowID)
                            .frame(width: 300)
                        Divider()
                    }
                    mainContent(width: contentWidth)
                }
            }
            .onChange(of: narrow) { _, _ in showCompactSidebar = false }
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .dropDestination(for: URL.self) { urls, _ in
            guard !urls.isEmpty, urls.allSatisfy({ $0.isFileURL && (RFMappingFileTypes.isRFMappingURL($0)
                || RFMappingFileTypes.companionKind($0) != nil) }) else { return false }
            openRFMaps(urls)
            return true
        }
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
    private func mainContent(width: CGFloat) -> some View {
        if store.isAwaitingStartupDocument {
            ProgressView("Opening RF mapping data…")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if store.hasData {
            VStack(spacing: 0) {
                PlotControlBar(store: store, width: width)
                Divider()
                if store.hasSelectedUnit {
                    PlotTabsView(store: store)
                } else if store.isSelectedUnitLoading {
                    ProgressView("Loading selected unit…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    unavailableUnitContent
                }
                if store.hasSelectedUnit {
                    DocumentStatusBar(store: store, registry: pairingCoordinator, windowID: pairingWindowID)
                }
                if let stage = store.loadingStage {
                    HStack(spacing: 10) {
                        Spacer()
                        Text(stage).font(.caption)
                        if let progress = store.reloadProgress {
                            Text("\(progress.loaded) / \(progress.total) units").font(.caption.monospacedDigit())
                            ProgressView(value: Double(progress.loaded), total: Double(progress.total))
                                .frame(width: 120)
                        } else {
                            ProgressView().controlSize(.small)
                        }
                    }.padding(8)
                }
                if let data = store.data, data.isIndexed, !store.isReloading, !store.isUnitCacheComplete {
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

private struct DocumentStatusBar: View {
    let store: RFMappingStore
    let registry: DocumentSyncRegistry
    let windowID: UUID
    @ObservedObject private var addOns = ViewerAddOns.shared

    var body: some View {
        let spatialRF = store.selectedTab == .rf || store.selectedTab == .results
        let labels = addOns.isEnabled("file_labels") ? registry.fileLabels(for: windowID) : []
        VStack(alignment: .leading, spacing: 3) {
            if spatialRF && !store.activeResultLayers.isEmpty {
                let cells = store.savedOverlayCells
                HStack {
                    if !cells.isEmpty {
                        SavedRFOverlayLegend(settings: store.displayDefaults, cells: cells,
                                             resultOnly: store.selectedTab == .results)
                    }
                    let status = store.savedResultStatus
                    Text(status).lineLimit(2).help(status)
                    Spacer(minLength: 0)
                    Button("Details") { store.inspectorRequest += 1 }.buttonStyle(.link)
                }
            }
            if !labels.isEmpty {
                let text = labels.joined(separator: "  ·  ")
                Label(text, systemImage: "tag").lineLimit(1).help(text)
            }
            Text(store.statusText).lineLimit(1).truncationMode(.middle).help(store.statusText)
        }
        .font(.caption)
        .foregroundStyle(.black)
        .padding(.horizontal, 12).padding(.vertical, 5)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.white)
    }
}

struct PlotMetricControls: View {
    @Bindable var store: RFMappingStore
    let stacked: Bool

    var body: some View {
        let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 10))
            : AnyLayout(HStackLayout(spacing: 14))
        layout {
            Picker("Value", selection: Binding(get: { store.valueMode }, set: store.setValueMode)) {
                ForEach(ResponseValueMode.allCases) { mode in
                    Text(mode.rawValue).tag(mode)
                        .disabled(mode == .meanFiringRate && store.data?.supportsMeanFiringRate != true)
                }
            }.fixedSize()
            HStack(spacing: 4) {
                Text("Bin (ms)")
                let bin = Binding(get: { store.timeResolutionMS }, set: store.setTimeResolution)
                TextField("Time bin (ms)", value: bin, format: .number.precision(.fractionLength(0...3)))
                    .multilineTextAlignment(.trailing).frame(width: 58)
                Stepper("Time bin", value: bin, in: store.baseBinMS()...store.totalTimeMS(), step: store.baseBinMS())
                    .labelsHidden()
            }
            Toggle("Polar layout", isOn: Binding(
                get: { store.spatialPlotFormat == .polar },
                set: { store.spatialPlotFormat = $0 ? .polar : .rectangular }
            ))
            .help("Switch between rectangular and polar maps (P)")
        }
    }
}

private struct PlotControlBar: View {
    @Bindable var store: RFMappingStore
    let width: CGFloat

    var body: some View {
        let narrow = width < 670
        VStack(alignment: .leading, spacing: 5) {
            if !narrow {
                PlotMetricControls(store: store, stacked: false)
            }
            HStack(spacing: narrow ? 5 : 8) {
                switch store.selectedTab {
                case .rf:
                    Toggle("A − B", isOn: Binding(get: { store.rfSubtractEnabled }, set: store.setRFSubtractEnabled))
                        .toggleStyle(.button).help("Subtract RF windows (-)")
                    Text(store.rfSubtractEnabled ? "A" : "Sum")
                    window("A", start: $store.plotRangeStartMS, end: $store.plotRangeEndMS, compact: narrow)
                    if store.rfSubtractEnabled {
                        Text("− B")
                        window("B", start: $store.subtractRangeStartMS, end: $store.subtractRangeEndMS, compact: narrow)
                    }
                    Text("ms").foregroundStyle(.secondary)
                    Button("Reset") { store.resetPlotRangeToDefault() }
                        .help("Restore saved RF windows for the active mode")
                case .results:
                    Picker("Saved detection", selection: $store.resultsMode) {
                        ForEach([RFOverlayMode.twoD, .oneD, .both]) { Text($0.rawValue).tag($0) }
                    }.fixedSize()
                    Picker("Polarity", selection: $store.resultsPolarity) {
                        ForEach(RFResultPolarity.allCases) { Text($0.rawValue.capitalized).tag($0) }
                    }.fixedSize()
                case .delayRGB:
                    Toggle("RGB composite", isOn: Binding(
                        get: { store.delayRGBMode == .rgb },
                        set: { store.delayRGBMode = $0 ? .rgb : .delay }
                    )).toggleStyle(.switch)
                    Text(store.delayRGBMode == .rgb ? "Response, delay and entropy" : "Peak bin delay")
                        .foregroundStyle(.secondary)
                case .timeline:
                    Text("Full time axis").foregroundStyle(.secondary)
                    Button("Clear selection") { store.clearTimelineSelection() }
                        .disabled(!store.hasTimeSelection)
                }
                Spacer(minLength: 0)
                if narrow && !(store.selectedTab == .rf && store.rfSubtractEnabled) {
                    Text(store.valueMode.unit).foregroundStyle(.secondary)
                        .help("Change the metric and time bin in Display (D)")
                }
            }.frame(height: 22)
        }
        .controlSize(.small)
        .padding(.horizontal, narrow ? 7 : 12)
        .padding(.vertical, 5)
        .background(.bar)
    }

    private func window(_ name: String, start: Binding<Double>, end: Binding<Double>, compact: Bool) -> some View {
        HStack(spacing: 4) {
            field("\(name) start", value: start, compact: compact)
            Text("–").fixedSize()
            field("\(name) end", value: end, compact: compact)
        }
    }

    private func field(_ name: String, value: Binding<Double>, compact: Bool) -> some View {
        let normalized = Binding(get: { value.wrappedValue }, set: { time in
            value.wrappedValue = time
            store.normalizePlotTimeRange()
        })
        return HStack(spacing: 3) {
            TextField(name, value: normalized, format: .number.precision(.fractionLength(0...3)))
                .multilineTextAlignment(.trailing).frame(width: compact ? 48 : 58)
                .accessibilityLabel("RF window \(name) in milliseconds")
            if !compact {
                Stepper(name, value: normalized, in: store.timeAxisStartMS()...store.timeAxisEndMS(),
                        step: store.baseBinMS()).labelsHidden()
            }
        }
    }
}

private struct PlotTabsView: View {
    @Bindable var store: RFMappingStore
    @State private var tuningPopover = false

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
                        let stacked = store.displayDefaults.tuningLayout == .stacked || geometry.size.width < 770
                        let fits = !stacked || geometry.size.height >= 510
                        let expanded = store.displayDefaults.showTuning && store.isTuningExpanded && fits
                        let layout = expanded && stacked
                            ? AnyLayout(VStackLayout(spacing: 0)) : AnyLayout(HStackLayout(spacing: 0))
                        layout {
                            Group {
                                if store.spatialPlotFormat == .polar {
                                    PolarMapView(store: store, kind: store.selectedTab == .results ? .results : .rf)
                                } else {
                                    HeatmapView(store: store, kind: store.selectedTab == .results ? .results : .rf)
                                }
                            }
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                            if expanded {
                                Divider()
                                HDTuningCompanionView(store: store)
                                    .frame(width: stacked ? nil : min(420, geometry.size.width * 0.4),
                                           height: stacked ? min(350, geometry.size.height * 0.43) : nil)
                            } else if store.displayDefaults.showTuning {
                                Button {
                                    if fits { store.tuningExpanded = true }
                                    else { tuningPopover.toggle() }
                                } label: {
                                    Image(systemName: "sidebar.right")
                                }
                                .help("Show HD tuning curve")
                                .accessibilityLabel("Show HD tuning curve")
                                .buttonStyle(.borderless)
                                .padding(6)
                                .popover(isPresented: $tuningPopover) {
                                    HDTuningCompanionView(store: store, close: { tuningPopover = false })
                                        .frame(width: 380, height: 360)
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
