import SwiftUI

struct SidebarView: View {
    @Bindable var store: RFMappingStore
    let registry: DocumentSyncRegistry
    let windowID: UUID

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if store.displayDefaults.showProbe {
                    DisclosureGroup("Probe", isExpanded: Binding(get: { store.isProbeExpanded }, set: { store.probeExpanded = $0 })) {
                        ProbeSidebarSection(store: store)
                    }
                    Divider()
                }
                if store.showWaveform {
                    DisclosureGroup("Waveform", isExpanded: Binding(get: { store.isWaveformExpanded }, set: { store.waveformExpanded = $0 })) {
                        WaveformSidebarSection(store: store)
                    }
                    Divider()
                }
                unitSection
                Divider()
                rfMapSection
                ForEach(registry.syncNotes(for: windowID), id: \.self) { note in
                    Text(note).font(.caption).foregroundStyle(.secondary)
                }
                Divider()
                Text(store.dataSummary)
                    .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                Button("Settings…") { store.isShowingSettings = true }
            }
            .padding(14)
        }
        .background(.bar)
    }

    private var rfMapSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Current RF map").font(.headline)
            Picker("RF map", selection: Binding(
                get: { store.selectedJSONPath },
                set: { path in
                    Task { @MainActor in
                        _ = await store.loadJSONAsync(path: path) {
                            ROIEditorWindows.shared.close(document: windowID)
                        }
                    }
                }
            )) {
                ForEach(store.availableJSONURLs, id: \.path) { url in
                    Text(JSONDiscovery.choiceLabel(for: url)).tag(url.path)
                }
            }
            .labelsHidden()
            .disabled(store.isAwaitingStartupDocument || store.isLoadingData)
            integerControl(
                title: "Tuning session",
                value: Binding(
                    get: { store.tuningSessionIndex },
                    set: store.setTuningSessionIndex
                ),
                range: 1...999
            )
            Text("Only the selected session is searched.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var unitSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Unit filter").font(.headline)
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
}

struct DisplayOptionsView: View {
    @Bindable var store: RFMappingStore

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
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

            Divider()
            RFOverlayLayerControls(store: store)
            Divider()
            Button("Save timing defaults") { store.saveTimingDefaults() }
                .help("Save Sum and A − B windows and the active mode for new windows and Reset")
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
}

@MainActor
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
