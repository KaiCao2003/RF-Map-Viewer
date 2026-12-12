import AppKit
import SwiftUI

@MainActor
final class CompanionGeneration: NSObject, ObservableObject, NSWindowDelegate {
    static let shared = CompanionGeneration()
    @Published private(set) var progress: String?
    @Published private(set) var outputs: [URL] = []
    @Published var error: String?
    private var window: NSWindow?
    private var task: Task<[URL], Error>?

    func open() {
        if let window {
            window.makeKeyAndOrderFront(nil)
            return
        }
        let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 650, height: 660),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Generate Probe and Waveform Files"
        window.isReleasedWhenClosed = false
        window.tabbingMode = .disallowed
        window.delegate = self
        self.window = window
        window.contentView = NSHostingView(rootView: CompanionGeneratorView(controller: self))
        window.center()
        window.makeKeyAndOrderFront(nil)
    }

    func canClose() -> Bool {
        guard task != nil else { return true }
        let alert = NSAlert()
        alert.messageText = "Generation is in progress"
        alert.informativeText = "Wait for generation to finish or cancel it in the generator window."
        alert.runModal()
        window?.makeKeyAndOrderFront(nil)
        return false
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { canClose() }

    func windowWillClose(_ notification: Notification) {
        outputs = []
        window?.contentView = nil
        window = nil
    }

    func cancel() { task?.cancel() }

    func start(_ generator: CompanionGenerator) {
        guard task == nil else { return }
        outputs = []
        progress = "Reading Kilosort files…"
        let worker = Task.detached(priority: .userInitiated) { [weak self] in
            try generator.generate { message in
                Task { @MainActor [weak self] in
                    if self?.task != nil { self?.progress = message }
                }
            }
        }
        task = worker
        Task {
            defer { task = nil; progress = nil }
            do { outputs = try await worker.value }
            catch is CancellationError { }
            catch { self.error = error.localizedDescription }
        }
    }
}

struct CompanionGeneratorView: View {
    @ObservedObject var controller: CompanionGeneration
    @State private var source = ""
    @State private var destination = ""
    @State private var probe = "ProbeA"
    @State private var positions = true
    @State private var waveforms = true
    @State private var goodOnly = true
    @State private var singleShank = false
    @State private var rawFile = ""
    @State private var channels = ""
    @State private var sampleRate = "30000"
    @State private var gain = ""

    var body: some View {
        VStack(spacing: 0) {
            Form {
                Section("Recording") {
                    fileField("Kilosort folder", value: $source)
                    fileField("Output folder", value: $destination)
                    Picker("Probe", selection: $probe) {
                        Text("Probe A").tag("ProbeA")
                        Text("Probe B").tag("ProbeB")
                    }
                }
                Section("Outputs") {
                    HStack(spacing: 20) {
                        Toggle("Probe positions", isOn: $positions)
                        Toggle("Waveforms", isOn: $waveforms)
                        Toggle("Good units only", isOn: $goodOnly)
                    }.toggleStyle(.checkbox)
                    Toggle("Single-shank probe when channel_shanks.npy is absent", isOn: $singleShank)
                }
                Section {
                    fileField("Raw AP binary", value: $rawFile, directory: false)
                    TextField("Channels including sync", text: $channels, prompt: Text("Required"))
                    TextField("Sampling rate (Hz)", text: $sampleRate)
                    TextField("AP gain (µV/count)", text: $gain, prompt: Text("Required"))
                } header: {
                    Text("Waveform recording")
                } footer: {
                    Text("Use an aligned little-endian int16 recording. Each waveform spans 0.5 ms before to 1.5 ms after its spike.")
                }.disabled(!waveforms)
            }
            .formStyle(.grouped)
            .disabled(controller.progress != nil)
            Divider()
            HStack(spacing: 10) {
                if let progress = controller.progress {
                    ProgressView().controlSize(.small)
                    Text(progress)
                    Spacer()
                    Button("Cancel") { controller.cancel() }
                } else {
                    if controller.outputs.isEmpty {
                        Text("Existing output folders are protected.").foregroundStyle(.secondary)
                    } else {
                        VStack(alignment: .leading) {
                            ForEach(controller.outputs, id: \.self) { url in
                                Text("Saved \(url.path)").font(.callout).lineLimit(1).truncationMode(.head)
                                    .help(url.path).textSelection(.enabled)
                            }
                        }
                    }
                    Spacer()
                    Button("Generate", action: generate).keyboardShortcut(.defaultAction)
                        .disabled(!positions && !waveforms)
                }
            }
            .padding(16)
        }
        .frame(minWidth: 610, minHeight: 560)
        .alert("Couldn’t generate companion files", isPresented: Binding(
            get: { controller.error != nil }, set: { if !$0 { controller.error = nil } }
        )) { Button("OK") { controller.error = nil } } message: { Text(controller.error ?? "") }
    }

    private func fileField(_ title: String, value: Binding<String>, directory: Bool = true) -> some View {
        HStack {
            TextField(title, text: value, prompt: Text(directory ? "Choose a folder" : "Choose a file"))
            Button("Browse…") {
                let panel = NSOpenPanel()
                panel.title = title
                panel.canChooseDirectories = directory
                panel.canChooseFiles = !directory
                panel.begin { result in
                    if result == .OK, let url = panel.url { value.wrappedValue = url.path }
                }
            }
            .accessibilityLabel("Browse for \(title)")
        }
    }

    private func generate() {
        func path(_ value: String) -> URL? {
            let input = value.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !input.isEmpty else { return nil }
            return URL(fileURLWithPath: (input as NSString).expandingTildeInPath)
        }
        guard let source = path(source), let destination = path(destination),
              (try? source.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true,
              (try? destination.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true else {
            controller.error = "Choose existing Kilosort and output folders."
            return
        }
        var recording: CompanionGenerator.Recording?
        if waveforms {
            guard let raw = path(rawFile), let channels = Int(channels.trimmingCharacters(in: .whitespaces)),
                  let rate = Double(sampleRate.trimmingCharacters(in: .whitespaces)),
                  let gain = Double(gain.trimmingCharacters(in: .whitespaces)) else {
                controller.error = "Choose the binary recording and enter the channel count, sampling rate and AP gain."
                return
            }
            recording = .init(file: raw, channelCount: channels, sampleRate: rate, gain: gain)
        }
        controller.start(CompanionGenerator(source: source, destination: destination, probe: probe,
                                            positions: positions, goodOnly: goodOnly, singleShank: singleShank,
                                            recording: recording))
    }
}
