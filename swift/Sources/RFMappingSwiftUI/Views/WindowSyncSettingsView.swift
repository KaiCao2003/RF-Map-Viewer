import SwiftUI

struct WindowSyncSettingsView: View {
    @Binding var settings: WindowSyncSettings

    var body: some View {
        Form {
            ForEach(WindowSyncSettings.sections, id: \.0) { title, rows in
                Section(title) {
                    ForEach(rows, id: \.0) { name, field in
                        Toggle(name, isOn: Binding(
                            get: { settings.fields.contains(field) },
                            set: { enabled in
                                if enabled { settings.fields.insert(field) } else { settings.fields.remove(field) }
                            }
                        ))
                    }
                }
            }
            Section("RF overlay layers by stimulus") {
                ForEach(OverlayStimulus.allCases, id: \.self) { stimulus in
                    LabeledContent(stimulus.rawValue.capitalized) {
                        VStack(alignment: .leading) {
                            ForEach(RFOverlayLayer.allCases) { layer in
                                Toggle(layer.title, isOn: Binding(
                                    get: { settings[stimulus].contains(layer) },
                                    set: { checked in
                                        if checked { settings[stimulus].insert(layer) }
                                        else { settings[stimulus].remove(layer) }
                                    }
                                ))
                            }
                        }
                    }
                }
            }.disabled(!settings.fields.contains(.overlayLayers))
        }.formStyle(.grouped)
    }
}
