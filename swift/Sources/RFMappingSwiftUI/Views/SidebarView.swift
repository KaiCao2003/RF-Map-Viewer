import SwiftUI

struct SidebarView: View {
    @Bindable var store: RFMappingStore
    @Bindable var pairingCoordinator: DocumentSyncRegistry
    let pairingWindowID: UUID
    let openFigureExporter: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                titleSection
                Divider()
                rfMapSection
                Divider()
                pairingSection
                Divider()
                if store.displayDefaults.showProbe {
                    DisclosureGroup("Probe", isExpanded: Binding(get: { store.isProbeExpanded }, set: { store.probeExpanded = $0 })) {
                        ProbeSidebarSection(store: store)
                    }
                }
                Divider()
                unitSection
                Divider()
                if store.showWaveform {
                    DisclosureGroup("Waveform", isExpanded: Binding(get: { store.isWaveformExpanded }, set: { store.waveformExpanded = $0 })) {
                        WaveformSidebarSection(store: store)
                    }
                }
                Divider()
                Button(store.showDisplayOptions ? "Hide (D)" : "Display Options (D)") {
                    store.showDisplayOptions.toggle()
                }
                RFOverlayLayerControls(store: store)
                if !store.activeResultLayers.isEmpty {
                    SavedRFOverlayLegend(settings: store.displayDefaults, cells: store.savedOverlayCells,
                                         resultOnly: store.selectedTab == .results)
                }
                if !store.savedResultInterval.isEmpty {
                    Text("Saved " + store.savedResultInterval).font(.caption).foregroundStyle(.secondary)
                }
                if store.showDisplayOptions { displaySection }
                Divider()
                HStack {
                    Button("Settings…") { store.isShowingSettings = true }
                    Button("Inspector…") { store.inspectorRequest += 1 }
                }
                actionSection
                shortcutHint
                Spacer(minLength: 12)
            }
            .padding(14)
        }
        .background(.bar)
    }

    private var pairingSection: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text("Window pairing").font(.headline)
            DocumentSyncControl(registry: pairingCoordinator, windowID: pairingWindowID)
            ForEach(pairingCoordinator.syncNotes(for: pairingWindowID), id: \.self) { note in
                Text(note).font(.caption).foregroundStyle(.secondary)
            }
            if addOns.installed["fast_switch"] != nil, let action = pairingCoordinator.counterpart(for: pairingWindowID) {
                Button(action.title) { pairingCoordinator.switchCounterpart(from: pairingWindowID) }
                    .disabled(action.target == nil).help(action.detail)
            }
        }
    }
    @ObservedObject private var addOns = ViewerAddOns.shared

    private var titleSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            Label("RF Map Viewer", systemImage: "waveform.path.ecg.rectangle")
                .font(.system(size: 17, weight: .semibold))
            if addOns.installed["file_labels"] != nil {
                let labels = pairingCoordinator.fileLabels(for: pairingWindowID)
                if !labels.isEmpty { Text(labels.joined(separator: "  ·  ")).font(.caption) }
            }
            Text(store.dataSummary)
                .font(.callout)
                .foregroundStyle(.secondary)
                .lineLimit(6)
                .textSelection(.enabled)
        }
    }

    private var rfMapSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Current RF map").font(.headline)
            Picker("RF map", selection: Binding(
                get: { store.selectedJSONPath },
                set: { path in
                    Task { @MainActor in
                        _ = await store.loadJSONAsync(path: path)
                    }
                }
            )) {
                ForEach(store.availableJSONURLs, id: \.path) { url in
                    Text(JSONDiscovery.choiceLabel(for: url)).tag(url.path)
                }
            }
            .labelsHidden()
            .disabled(store.isAwaitingStartupDocument || store.isLoadingData)
            HStack {
                Button("Open…") { store.isImporting = true }
                Button("Reload") { Task { await store.reloadDocument() } }
                    .disabled(!store.hasData)
            }.disabled(store.isLoadingData)
            integerControl(
                title: "Tuning session",
                value: Binding(
                    get: { store.tuningSessionIndex },
                    set: store.setTuningSessionIndex
                ),
                range: 1...999
            )
            Text("Exact positive session; missing sessions do not fall back")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var unitSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Unit").font(.headline)
            HStack(spacing: 6) {
                Button { store.stepUnit(-1) } label: { Image(systemName: "chevron.left") }
                    .help("Previous unit (← or [)")
                    .disabled(store.navigationUnitIDs.isEmpty)

                Picker("Unit", selection: Binding(
                    get: { store.selectedUnitID ?? store.navigationUnitIDs.first ?? 0 },
                    set: { store.selectUnitID($0) }
                )) {
                    if let unitID = store.selectedUnitID,
                       !store.navigationUnitIDs.contains(unitID) {
                        Text("N/A  cluster \(unitID)")
                            .tag(unitID)
                            .disabled(true)
                    }
                    if let data = store.data {
                        ForEach(store.navigationUnitIDs, id: \.self) { unitID in
                            if let index = data.unitIndex(forUnitID: unitID) {
                                Text("\(String(format: "%03d", index))  cluster \(unitID)")
                                    .tag(unitID)
                            } else {
                                Text("N/A  cluster \(unitID)")
                                    .tag(unitID)
                            }
                        }
                    }
                }
                .labelsHidden()
                .disabled(store.navigationUnitIDs.isEmpty)

                Button { store.stepUnit(1) } label: { Image(systemName: "chevron.right") }
                    .help("Next unit (→ or ])")
                    .disabled(store.navigationUnitIDs.isEmpty)
            }

            Toggle(
                "Hide units with zero-spike RF bins",
                isOn: Binding(
                    get: { store.rfFilterUnitsWithZeroBins },
                    set: store.setRFUnitQualityFilterEnabled
                )
            )
            .help("Uses native spatial bins summed over the current RF window A before display rebinning or smoothing")

            integerControl(
                title: "Zero-bin threshold",
                value: Binding(
                    get: { store.rfZeroBinThreshold },
                    set: store.setRFZeroBinThreshold
                ),
                range: 1...store.rfZeroBinThresholdEditMaximum
            )
            .disabled(!store.rfFilterUnitsWithZeroBins)

            Text(store.unitQualityFilterStatusText)
                .font(.caption)
                .foregroundStyle(
                    store.qualityFilteredUnitIDs.isEmpty ? Color.orange : Color.secondary
                )
                .fixedSize(horizontal: false, vertical: true)

            Text(store.unitStatsText)
                .font(.callout.weight(.semibold))
                .lineLimit(4)
        }
    }

    private var displaySection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Display").font(.headline)
            Button("Save timing defaults") { store.saveTimingDefaults() }
                .help("Save Sum, A − B windows and the active mode for new windows and Reset")
            Toggle("Invert Y (MATLAB flip)", isOn: $store.flipY)

            integerControl(
                title: "X bins",
                value: Binding(
                    get: { store.xBins },
                    set: { store.xBins = $0; store.normalizeControls() }
                ),
                range: 1...(store.data?.nX ?? 1)
            )

            integerControl(
                title: "Y bins",
                value: Binding(
                    get: { store.yBins },
                    set: { store.yBins = $0; store.normalizeControls() }
                ),
                range: 1...(store.data?.nY ?? 1)
            )

            integerControl(
                title: "Smooth",
                value: Binding(
                    get: { store.smoothRadius },
                    set: { store.smoothRadius = $0; store.normalizeControls() }
                ),
                range: 0...3
            )

            if store.canChoosePalette {
                Picker("Palette", selection: $store.palette) {
                    ForEach(RFPalette.allCases) { palette in
                        Text(palette.rawValue).tag(palette)
                    }
                }
            } else {
                LabeledContent("RF palette", value: store.rfMapPalette.name)
            }

            if store.spatialPlotFormat == .polar {
                Picker("Polar radius", selection: $store.polarRadiusMode) {
                    ForEach(PolarRadiusMode.allCases) { mode in
                        Text(mode.rawValue).tag(mode)
                    }
                }
            }

            DisclosureGroup("Advanced") {
                Stepper(
                    "Delay response floor \(String(format: "%.0f", store.responseFloor))",
                    value: Binding(
                        get: { store.responseFloor },
                        set: { store.responseFloor = $0; store.normalizeControls() }
                    ),
                    in: 0...9999,
                    step: 1
                )
                .padding(.top, 6)
            }
            .foregroundStyle(.secondary)
        }
    }

    private func integerControl(
        title: String,
        value: Binding<Int>,
        range: ClosedRange<Int>
    ) -> some View {
        HStack {
            Text(title)
            Spacer()
            TextField(title, value: value, format: .number)
                .multilineTextAlignment(.trailing)
                .frame(width: 44)
            Stepper(title, value: value, in: range)
                .labelsHidden()
        }
    }

    private var selectedCellSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Selected cell").font(.headline)
            Text(store.displayedCellText)
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var actionSection: some View {
        VStack(alignment: .leading, spacing: 7) {
            Button("Export Figures…", action: openFigureExporter)
                .disabled(!store.isUnitCacheComplete || store.locallyNavigableUnitIDs.isEmpty)
            HStack {
                Button("Export displayed CSV") { store.prepareExport() }
                    .disabled(!store.hasSelectedUnit)
                Button("Full range") { store.clearTimelineSelection() }
                    .disabled(!store.hasTimeSelection)
            }
        }
    }

    private var shortcutHint: some View {
        Text("←/→ unit   ↑/↓ timeline   1–4 views\nP rectangle/polar   ⇧P palette   Esc close/clear/full range")
            .font(.caption)
            .foregroundStyle(.tertiary)
    }
}
