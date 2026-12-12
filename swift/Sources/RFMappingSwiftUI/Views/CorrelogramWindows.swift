import AppKit
import SwiftUI

@MainActor
final class CorrelogramWindows: NSObject, NSWindowDelegate {
    static let shared = CorrelogramWindows()
    private enum Target: Hashable {
        case auto(UUID?)
        case cross
    }

    private var windows: [Target: (window: NSWindow, inputs: () -> [RecordingInput])] = [:]
    var recordingInputs: [RecordingInput] { windows.values.flatMap { $0.inputs() } }

    func open(document: UUID?, cross: Bool = false) {
        let target = cross ? Target.cross : .auto(document)
        if let window = windows[target]?.window {
            window.makeKeyAndOrderFront(nil)
            return
        }
        let store = document.flatMap { DocumentSyncRegistry.shared.store(for: $0) }
        let size = cross ? CGSize(width: 1040, height: 820) : CGSize(width: 760, height: 540)
        let window = NSWindow(contentRect: CGRect(origin: .zero, size: size),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = cross ? "Cross-correlograms" : "Autocorrelogram"
        window.isReleasedWhenClosed = false
        window.tabbingMode = .disallowed
        window.delegate = self
        if cross {
            let model = CrossCorrelogramModel(store: store)
            windows[target] = (window, { model.plot?.recordingInputs ?? [] })
            window.contentView = NSHostingView(rootView: CrossCorrelogramView(model: model) { [weak window] in window?.close() })
        } else {
            let model = AutocorrelogramModel(store: store)
            windows[target] = (window, { model.recordingInputs })
            window.contentView = NSHostingView(rootView: AutocorrelogramView(model: model) { [weak window] in window?.close() })
        }
        window.center()
        window.makeKeyAndOrderFront(nil)
    }

    func close(document: UUID) { windows[.auto(document)]?.window.close() }

    func windowWillClose(_ notification: Notification) {
        guard let window = notification.object as? NSWindow,
              let entry = windows.first(where: { $0.value.window === window }) else { return }
        windows.removeValue(forKey: entry.key)
        window.contentView = nil
    }
}

struct AutocorrelogramView: View {
    @Bindable var model: AutocorrelogramModel
    var close: () -> Void
    @ObservedObject private var addons = ViewerAddOns.shared

    var body: some View {
        VStack(spacing: 14) {
            Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 8) {
                sourceRow("Open Ephys", url: model.session) {
                    chooseFolder(title: "Choose Open Ephys Session", initial: model.session ?? model.document?.url.deletingLastPathComponent()) {
                        model.chooseSession($0)
                    }
                }
                sourceRow("Kilosort", url: model.sorting) {
                    if let session = model.session { chooseSorting(for: session) }
                }.disabled(!model.checkedSession || model.checkingSource)
            }
            HStack(spacing: 12) {
                HStack(spacing: 4) {
                    Button { model.stepUnit(-1) } label: { Image(systemName: "chevron.left") }
                        .keyboardShortcut(.leftArrow, modifiers: [])
                        .help("Previous unit").accessibilityLabel("Previous unit")
                    Picker("Unit", selection: $model.selectedUnit) {
                        if model.selectedUnit == nil || !model.unitIDs.contains(model.selectedUnit ?? 0) {
                            Text(model.selectedUnit.map { "Unit \($0) · N/A" } ?? "Unit").tag(model.selectedUnit)
                        }
                        ForEach(model.unitIDs, id: \.self) { id in Text("Unit \(id)").tag(Optional(id)) }
                    }
                    .labelsHidden().frame(width: 115)
                    Button { model.stepUnit(1) } label: { Image(systemName: "chevron.right") }
                        .keyboardShortcut(.rightArrow, modifiers: [])
                        .help("Next unit").accessibilityLabel("Next unit")
                }
                .disabled(model.unitIDs.isEmpty)
                Divider().frame(height: 18)
                Picker("Bin", selection: $model.binMS) {
                    ForEach([0.25, 0.5, 1, 2, 5], id: \.self) { ms in Text("\(ms.formatted()) ms").tag(ms) }
                }.fixedSize()
                Picker("Window", selection: $model.windowMS) {
                    ForEach([10.0, 25, 50, 100, 250], id: \.self) { ms in Text("±\(ms.formatted()) ms").tag(ms) }
                }.fixedSize()
                Spacer(minLength: 0)
                let request = model.request
                CorrelogramSaveButton(figure: figure, name: filename, inputs: model.recordingInputs) {
                    model.request == request && model.currentPlot != nil
                }
            }
            Group {
                if let figure {
                    figure
                } else if let error = model.sourceError ?? model.plotError {
                    VStack(spacing: 10) {
                        Text(error).multilineTextAlignment(.center)
                        Button("Retry") { model.retry() }
                    }
                    .padding()
                } else if model.checkingSource || model.request != nil {
                    ProgressView(model.checkingSource ? "Checking recording sources…" : "Computing autocorrelogram…")
                } else {
                    Text(model.session == nil ? "Choose an Open Ephys session folder." :
                         (model.sorting == nil ? "Choose the Kilosort output for this session." : "Select a unit available in this RF map."))
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(.background, in: RoundedRectangle(cornerRadius: 8))
            .clipShape(RoundedRectangle(cornerRadius: 8))
        }
        .padding(16)
        .frame(minWidth: 660, minHeight: 392)
        .onChange(of: addons.isEnabled("acg")) { _, installed in if !installed { close() } }
        .onChange(of: model.document, initial: true) { old, new in
            if new != nil || old != nil { model.documentChanged(from: old, to: new) }
        }
        .task(id: model.sourceRevision) {
            if let session = await model.resolveSource(), !Task.isCancelled { chooseSorting(for: session) }
        }
        .task(id: model.request) { await model.refresh() }
    }

    private func sourceRow(_ label: String, url: URL?, action: @escaping () -> Void) -> some View {
        GridRow {
            Text(label)
            Text(url?.path(percentEncoded: false) ?? "No folder selected")
                .foregroundStyle(.secondary).lineLimit(1).truncationMode(.head)
                .frame(maxWidth: .infinity, alignment: .leading)
                .help(url?.path ?? "")
            Button("Choose…", action: action).accessibilityLabel("Choose \(label) folder")
        }
    }

    private func chooseFolder(title: String, initial: URL?, action: @escaping (URL) -> Void) {
        let panel = NSOpenPanel()
        panel.title = title
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.directoryURL = initial
        panel.begin { response in
            if response == .OK, let url = panel.url { action(url) }
        }
    }

    private func chooseSorting(for session: URL) {
        chooseFolder(title: "Choose Kilosort Output", initial: model.sorting ?? session.deletingLastPathComponent()) {
            model.chooseSorting($0, for: session)
        }
    }

    private var figure: CorrelogramFigure? {
        guard let plot = model.currentPlot, let request = model.request else { return nil }
        return CorrelogramFigure(histogram: plot, source: request.source)
    }

    private var filename: String {
        guard let request = model.request else { return "autocorrelogram" }
        return "\(request.source.session.lastPathComponent)_\(request.source.sorting.lastPathComponent)_unit\(request.unitID)_acg"
    }
}
