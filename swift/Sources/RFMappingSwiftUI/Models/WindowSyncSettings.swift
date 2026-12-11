import Foundation

enum OverlayStimulus: String, CaseIterable {
    case bar, square

    init?(url: URL, metadata: [String: RFMapJSONValue]) {
        let stem = url.deletingPathExtension().lastPathComponent.lowercased()
        switch metadata["stimulusGeometry"] {
        case .string("bar"), .string("vertical_bar_full_height"), .string("horizontal_bar_full_width"): self = .bar
        case .string("square"): self = .square
        default:
            let bar = metadata["isVerticalBar"] ?? .bool(stem.hasPrefix("bar_") || stem.contains("vertical_bar"))
            if bar == .bool(true) || metadata["fullHeightBar"] == .bool(true) {
                self = .bar
            } else if ["regular_", "bar_", "allocentric_pixelbins_", "rotation_", "egocentric_"].contains(where: stem.hasPrefix)
                        || ["isRotation", "isBackgroundMoving", "isVerticalBar", "isAllocentricPixelBins"].contains(where: { metadata[$0] != nil }) {
                self = .square
            } else { return nil }
        }
    }
}

struct WindowSyncSettings: Codable, Equatable {
    var fields = ViewerSyncFields.all
    var barLayers: Set<RFOverlayLayer> = [.excitatory1D, .inhibitory1D]
    var squareLayers: Set<RFOverlayLayer> = [.excitatory2D, .inhibitory2D]

    subscript(_ stimulus: OverlayStimulus) -> Set<RFOverlayLayer> {
        get { stimulus == .bar ? barLayers : squareLayers }
        set { if stimulus == .bar { barLayers = newValue } else { squareLayers = newValue } }
    }

    static let sections: [(String, [(String, ViewerSyncFields)])] = [
        ("Navigation", [("Selected unit", .unit), ("Selected spatial cell", .selectedCell), ("Active view", .selectedTab)]),
        ("RF map", [("RF overlay visibility", .overlayVisibility), ("RF overlay layers", .overlayLayers),
                    ("RF time windows", .plotRange), ("Metric", .valueMode), ("X bins", .xBins), ("Y bins", .yBins),
                    ("Spatial smoothing", .smoothing), ("Palette", .palette), ("Rectangular / polar layout", .spatialFormat),
                    ("Polar radius", .polarRadius), ("Invert Y", .flipY), ("Delay / RGB mode", .delayRGBMode),
                    ("Response floor", .responseFloor)]),
        ("Timeline", [("Active time bin", .activeTime), ("Selected time interval", .timelineSelection),
                      ("Time bin width", .timeResolution), ("Scroll position", .timelineScroll)]),
        ("Companion panels", [("Tuning curve display", .tuningDisplay), ("Panel visibility and options", .panelOptions)])
    ]
}
