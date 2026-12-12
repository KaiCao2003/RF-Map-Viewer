import SwiftUI

struct DocumentToolbar: View {
    @Bindable var store: RFMappingStore
    let registry: DocumentSyncRegistry
    let windowID: UUID
    let compact: Bool
    let toggleSidebar: () -> Void
    let openOutput: () -> Void
    @Binding var sidebarPresented: Bool
    @ObservedObject private var addOns = ViewerAddOns.shared

    var body: some View {
        HStack(spacing: compact ? 4 : 8) {
            Button(action: toggleSidebar) { Image(systemName: "sidebar.leading") }
                .accessibilityLabel("Show or hide sidebar")
                .help("Probe, waveform, unit filter and recording details")
                .popover(isPresented: $sidebarPresented) {
                    SidebarView(store: store, registry: registry, windowID: windowID)
                        .frame(width: 300, height: 440)
                }
            Divider().frame(height: 18)
            unitControls
            DocumentSyncControl(registry: registry, windowID: windowID)
                .frame(maxWidth: compact ? 31 : 150)
            if addOns.isEnabled("fast_switch"), let action = registry.counterpart(for: windowID) {
                Button { registry.switchCounterpart(from: windowID) } label: {
                    Label(action.title, systemImage: "arrow.left.arrow.right")
                }
                .disabled(action.target == nil).help(action.detail)
            }
            Spacer(minLength: 0)
            Button { store.showDisplayOptions.toggle() } label: {
                Label("Display", systemImage: "slider.horizontal.3")
            }
            .help("Display options and RF overlays (D)")
            .popover(isPresented: $store.showDisplayOptions) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Display").font(.headline)
                        PlotMetricControls(store: store, stacked: true)
                        Divider()
                        DisplayOptionsView(store: store)
                    }.padding(14)
                }
                .frame(width: 326, height: 490)
            }
            Button { store.isImporting = true } label: { Label("Open", systemImage: "folder") }
                .help("Open RF maps (⌘O)")
            Button { Task { await store.reloadDocument() } } label: {
                Label("Reload", systemImage: "arrow.clockwise")
            }
            .help("Reload this recording and its companions (⌘R)")
            .disabled(store.isLoadingData || store.isReloading)
            Menu {
                Button("Export Figures…", action: openOutput)
                    .disabled(store.locallyNavigableUnitIDs.isEmpty)
                Button("Export Displayed CSV…") { store.prepareExport() }
                    .disabled(!store.hasSelectedUnit)
            } label: {
                Label("Export", systemImage: "square.and.arrow.up")
            }
            .fixedSize().disabled(!store.canExport).help("Export figures or the displayed CSV matrix")
            Button { store.inspectorRequest += 1 } label: { Label("Inspector", systemImage: "sidebar.trailing") }
                .help("Inspect the current unit and saved RF results")
        }
        .labelStyle(ToolbarLabels(compact: compact))
        .controlSize(compact ? .mini : .small)
        .padding(.horizontal, compact ? 6 : 12)
        .padding(.vertical, 6)
        .background(.bar)
    }

    private var unitControls: some View {
        let ids = store.navigationUnitIDs
        return HStack(spacing: 4) {
            Button { store.stepUnit(-1) } label: { Image(systemName: "chevron.left") }
                .accessibilityLabel("Previous unit").help("Previous unit (← or [)")
            Picker("Unit", selection: Binding(
                get: { store.selectedUnitID ?? ids.first ?? 0 }, set: { store.selectUnitID($0) }
            )) {
                if let id = store.selectedUnitID, !ids.contains(id) {
                    Text("N/A  cluster \(id)").tag(id).disabled(true)
                } else if ids.isEmpty {
                    Text("No visible units").tag(0)
                }
                ForEach(ids, id: \.self) { id in
                    let index = store.data?.unitIndex(forUnitID: id).map { String(format: "%03d", $0) } ?? "N/A"
                    Text("\(index)  cluster \(id)").tag(id)
                }
            }
            .labelsHidden().frame(width: compact ? 116 : 158)
            .help(store.headerTitle)
            Button { store.stepUnit(1) } label: { Image(systemName: "chevron.right") }
                .accessibilityLabel("Next unit").help("Next unit (→ or ])")
        }
        .disabled(ids.isEmpty)
    }
}

private struct ToolbarLabels: LabelStyle {
    let compact: Bool

    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.icon
            if !compact { configuration.title.lineLimit(1) }
        }
        .accessibilityRepresentation { configuration.title }
    }
}
