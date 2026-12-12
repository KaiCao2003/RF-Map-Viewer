import Foundation

struct ViewerSyncFields: OptionSet, Codable, Sendable {
    let rawValue: UInt32

    static let unit = Self(rawValue: 1 << 0)
    static let valueMode = Self(rawValue: 1 << 1)
    static let activeTime = Self(rawValue: 1 << 2)
    static let timelineSelection = Self(rawValue: 1 << 3)
    static let plotRange = Self(rawValue: 1 << 4)
    static let timeResolution = Self(rawValue: 1 << 5)
    static let xBins = Self(rawValue: 1 << 6)
    static let yBins = Self(rawValue: 1 << 7)
    static let smoothing = Self(rawValue: 1 << 8)
    static let flipY = Self(rawValue: 1 << 9)
    static let palette = Self(rawValue: 1 << 10)
    static let polarRadius = Self(rawValue: 1 << 11)
    static let spatialFormat = Self(rawValue: 1 << 12)
    static let delayRGBMode = Self(rawValue: 1 << 13)
    static let responseFloor = Self(rawValue: 1 << 14)
    static let selectedTab = Self(rawValue: 1 << 15)
    static let selectedCell = Self(rawValue: 1 << 16)
    static let timelineScroll = Self(rawValue: 1 << 17)

    static let tuningDisplay = Self(rawValue: 1 << 18)
    static let panelOptions = Self(rawValue: 1 << 21)
    static let companionDisplay: Self = [.tuningDisplay, .panelOptions]
    static let overlayVisibility = Self(rawValue: 1 << 19)
    static let overlayLayers = Self(rawValue: 1 << 20)
    static let overlay: Self = [.overlayVisibility, .overlayLayers]

    static let all: Self = [
        .unit, .valueMode, .activeTime, .timelineSelection, .plotRange,
        .timeResolution, .xBins, .yBins, .smoothing, .flipY, .palette,
        .polarRadius, .spatialFormat, .delayRGBMode, .responseFloor,
        .selectedTab, .selectedCell, .timelineScroll, .companionDisplay, .overlay
    ]
}

/// Border style is an application preference. Colors and width travel with
/// the RF overlay controls, even when two stimulus types use different masks.
struct RFOverlayAppearance: Equatable, Sendable {
    var width: Double
    var excitatory2D: String
    var excitatory1D: String
    var excitatoryOverlap: String
    var inhibitory2D: String
    var inhibitory1D: String
    var inhibitoryOverlap: String
}

extension ViewerDisplayDefaults {
    var overlayAppearance: RFOverlayAppearance {
        get {
            RFOverlayAppearance(width: overlayWidth, excitatory2D: overlay2DColor,
                excitatory1D: overlay1DColor, excitatoryOverlap: overlayIntersectionColor,
                inhibitory2D: overlayInhibitory2DColor, inhibitory1D: overlayInhibitory1DColor,
                inhibitoryOverlap: overlayInhibitoryIntersectionColor)
        }
        set {
            overlayWidth = newValue.width
            overlay2DColor = newValue.excitatory2D
            overlay1DColor = newValue.excitatory1D
            overlayIntersectionColor = newValue.excitatoryOverlap
            overlayInhibitory2DColor = newValue.inhibitory2D
            overlayInhibitory1DColor = newValue.inhibitory1D
            overlayInhibitoryIntersectionColor = newValue.inhibitoryOverlap
        }
    }
}

/// The durable viewer controls shared by paired windows. File identity,
/// transient hover state, dialogs, errors, and window geometry intentionally
/// remain local to each window.
struct ViewerSyncState: Equatable, Sendable {
    /// Unit identity, not a file-local array position. A paired target may not
    /// contain this ID and then deliberately enters its N/A state.
    var unitID: Int
    var valueMode: ResponseValueMode
    /// Physical time is authoritative because paired files may have different
    /// time axes, grouping, spatial grids, and unit lists.
    var activeTimeMS: Double
    var rangeStartMS: Double
    var rangeEndMS: Double
    var plotRangeStartMS: Double
    var plotRangeEndMS: Double
    var timeResolutionMS: Double
    var xBins: Int
    var yBins: Int
    var smoothRadius: Int
    var flipY: Bool
    var palette: RFPalette
    var polarRadiusMode: PolarRadiusMode
    var spatialPlotFormat: SpatialPlotFormat
    let delayRGBMode: DelayRGBMode
    let responseFloor: Double
    let selectedTab: PlotTab
    var selectedCell: CellRef?
    var timelineRangeAnchorMS: Double?
    let timelineScrollFraction: Double

    var rfSubtractEnabled = false
    var subtractRangeStartMS = 0.0
    var subtractRangeEndMS = 80.0

    var tuningStyle = TuningPlotStyle.auto
    var tuningLayout = TuningPaneLayout.sideBySide
    var tuningBins = HDTuningData.defaultDisplayBins
    var tuningSmoothing = true
    var tuningSigmaDegrees = HDTuningData.defaultSmoothSigma * 360 / Double(HDTuningData.defaultDisplayBins)
    var tuningSharedScale = false
    var tuningSession = 1
    var showWaveform = true
    var waveformChannels = WaveformChannelMode.sameXColumn
    var showTuning = true
    var showProbe = true
    var autoLoadTuning = true
    var autoLoadProbe = true
    var showProbeUnitInfo = true
    var overlayAppearance = ViewerDisplayDefaults().overlayAppearance
    var overlayLayers: Set<RFOverlayLayer> = []
    var overlayEnabled = true

    var rfMapPalette: RFMapPalette { RFMapPalette(palette, subtract: rfSubtractEnabled) }

    var tuningSigmaInReferenceBins: Double {
        tuningSigmaDegrees * Double(HDTuningData.defaultDisplayBins) / 360
    }

    func changedFields(comparedTo baseline: ViewerSyncState) -> ViewerSyncFields {
        var fields: ViewerSyncFields = []
        if unitID != baseline.unitID { fields.insert(.unit) }
        if valueMode != baseline.valueMode { fields.insert(.valueMode) }
        if activeTimeMS != baseline.activeTimeMS { fields.insert(.activeTime) }
        if rangeStartMS != baseline.rangeStartMS
            || rangeEndMS != baseline.rangeEndMS
            || timelineRangeAnchorMS != baseline.timelineRangeAnchorMS {
            fields.insert(.timelineSelection)
        }
        if plotRangeStartMS != baseline.plotRangeStartMS
            || plotRangeEndMS != baseline.plotRangeEndMS
            || rfSubtractEnabled != baseline.rfSubtractEnabled
            || subtractRangeStartMS != baseline.subtractRangeStartMS
            || subtractRangeEndMS != baseline.subtractRangeEndMS {
            fields.insert(.plotRange)
        }
        if timeResolutionMS != baseline.timeResolutionMS { fields.insert(.timeResolution) }
        if xBins != baseline.xBins { fields.insert(.xBins) }
        if yBins != baseline.yBins { fields.insert(.yBins) }
        if smoothRadius != baseline.smoothRadius { fields.insert(.smoothing) }
        if flipY != baseline.flipY { fields.insert(.flipY) }
        if palette != baseline.palette { fields.insert(.palette) }
        if polarRadiusMode != baseline.polarRadiusMode { fields.insert(.polarRadius) }
        if spatialPlotFormat != baseline.spatialPlotFormat { fields.insert(.spatialFormat) }
        if delayRGBMode != baseline.delayRGBMode { fields.insert(.delayRGBMode) }
        if responseFloor != baseline.responseFloor { fields.insert(.responseFloor) }
        if selectedTab != baseline.selectedTab { fields.insert(.selectedTab) }
        if selectedCell != baseline.selectedCell { fields.insert(.selectedCell) }
        if abs(timelineScrollFraction - baseline.timelineScrollFraction) > 1e-6 {
            fields.insert(.timelineScroll)
        }
        if tuningStyle != baseline.tuningStyle || tuningLayout != baseline.tuningLayout
            || tuningBins != baseline.tuningBins || tuningSmoothing != baseline.tuningSmoothing
            || tuningSigmaDegrees != baseline.tuningSigmaDegrees || tuningSharedScale != baseline.tuningSharedScale
            || tuningSession != baseline.tuningSession { fields.insert(.tuningDisplay) }
        if showTuning != baseline.showTuning || showProbe != baseline.showProbe || showWaveform != baseline.showWaveform
            || autoLoadTuning != baseline.autoLoadTuning || autoLoadProbe != baseline.autoLoadProbe
            || showProbeUnitInfo != baseline.showProbeUnitInfo
            || waveformChannels != baseline.waveformChannels { fields.insert(.panelOptions) }
        if overlayLayers != baseline.overlayLayers || overlayAppearance != baseline.overlayAppearance {
            fields.insert(.overlayLayers)
        }
        if overlayEnabled != baseline.overlayEnabled { fields.insert(.overlayVisibility) }
        return fields
    }

    func merging(_ incoming: ViewerSyncState, fields: ViewerSyncFields) -> ViewerSyncState {
        ViewerSyncState(
            unitID: fields.contains(.unit) ? incoming.unitID : unitID,
            valueMode: fields.contains(.valueMode) ? incoming.valueMode : valueMode,
            activeTimeMS: fields.contains(.activeTime) ? incoming.activeTimeMS : activeTimeMS,
            rangeStartMS: fields.contains(.timelineSelection) ? incoming.rangeStartMS : rangeStartMS,
            rangeEndMS: fields.contains(.timelineSelection) ? incoming.rangeEndMS : rangeEndMS,
            plotRangeStartMS: fields.contains(.plotRange) ? incoming.plotRangeStartMS : plotRangeStartMS,
            plotRangeEndMS: fields.contains(.plotRange) ? incoming.plotRangeEndMS : plotRangeEndMS,
            timeResolutionMS: fields.contains(.timeResolution) ? incoming.timeResolutionMS : timeResolutionMS,
            xBins: fields.contains(.xBins) ? incoming.xBins : xBins,
            yBins: fields.contains(.yBins) ? incoming.yBins : yBins,
            smoothRadius: fields.contains(.smoothing) ? incoming.smoothRadius : smoothRadius,
            flipY: fields.contains(.flipY) ? incoming.flipY : flipY,
            palette: fields.contains(.palette) ? incoming.palette : palette,
            polarRadiusMode: fields.contains(.polarRadius) ? incoming.polarRadiusMode : polarRadiusMode,
            spatialPlotFormat: fields.contains(.spatialFormat) ? incoming.spatialPlotFormat : spatialPlotFormat,
            delayRGBMode: fields.contains(.delayRGBMode) ? incoming.delayRGBMode : delayRGBMode,
            responseFloor: fields.contains(.responseFloor) ? incoming.responseFloor : responseFloor,
            selectedTab: fields.contains(.selectedTab) ? incoming.selectedTab : selectedTab,
            selectedCell: fields.contains(.selectedCell) ? incoming.selectedCell : selectedCell,
            timelineRangeAnchorMS: fields.contains(.timelineSelection)
                ? incoming.timelineRangeAnchorMS
                : timelineRangeAnchorMS,
            timelineScrollFraction: fields.contains(.timelineScroll)
                ? incoming.timelineScrollFraction
                : timelineScrollFraction,
            rfSubtractEnabled: fields.contains(.plotRange) ? incoming.rfSubtractEnabled : rfSubtractEnabled,
            subtractRangeStartMS: fields.contains(.plotRange) ? incoming.subtractRangeStartMS : subtractRangeStartMS,
            subtractRangeEndMS: fields.contains(.plotRange) ? incoming.subtractRangeEndMS : subtractRangeEndMS,
            tuningStyle: fields.contains(.tuningDisplay) ? incoming.tuningStyle : tuningStyle,
            tuningLayout: fields.contains(.tuningDisplay) ? incoming.tuningLayout : tuningLayout,
            tuningBins: fields.contains(.tuningDisplay) ? incoming.tuningBins : tuningBins,
            tuningSmoothing: fields.contains(.tuningDisplay) ? incoming.tuningSmoothing : tuningSmoothing,
            tuningSigmaDegrees: fields.contains(.tuningDisplay) ? incoming.tuningSigmaDegrees : tuningSigmaDegrees,
            tuningSharedScale: fields.contains(.tuningDisplay) ? incoming.tuningSharedScale : tuningSharedScale,
            tuningSession: fields.contains(.tuningDisplay) ? incoming.tuningSession : tuningSession,
            showWaveform: fields.contains(.panelOptions) ? incoming.showWaveform : showWaveform,
            waveformChannels: fields.contains(.panelOptions) ? incoming.waveformChannels : waveformChannels,
            showTuning: fields.contains(.panelOptions) ? incoming.showTuning : showTuning,
            showProbe: fields.contains(.panelOptions) ? incoming.showProbe : showProbe,
            autoLoadTuning: fields.contains(.panelOptions) ? incoming.autoLoadTuning : autoLoadTuning,
            autoLoadProbe: fields.contains(.panelOptions) ? incoming.autoLoadProbe : autoLoadProbe,
            showProbeUnitInfo: fields.contains(.panelOptions) ? incoming.showProbeUnitInfo : showProbeUnitInfo,
            overlayAppearance: fields.contains(.overlayLayers) ? incoming.overlayAppearance : overlayAppearance,
            overlayLayers: fields.contains(.overlayLayers) ? incoming.overlayLayers : overlayLayers,
            overlayEnabled: fields.contains(.overlayVisibility) ? incoming.overlayEnabled : overlayEnabled
        )
    }

    func replacingUnitID(_ unitID: Int) -> ViewerSyncState {
        var state = self
        state.unitID = unitID
        return state
    }

    func matchesAppliedState(_ other: ViewerSyncState) -> Bool {
        changedFields(comparedTo: other).isEmpty
    }
}
