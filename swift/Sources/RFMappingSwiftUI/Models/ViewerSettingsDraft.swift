import Foundation

/// Keep unsaved edits separate from live plots and synchronized windows.
struct ViewerSettingsDraft: Equatable {
    var display: ViewerDisplayDefaults
    var timing: RFMappingStore.TimingDefaults
    var filterUnits: Bool
    var zeroBinThreshold: Int
    var tuningSession: Int
    var showWaveform: Bool
    var waveformChannels: WaveformChannelMode
    var openInTabs: Bool

    var visibleTabs: [PlotTab] {
        PlotTab.allCases.filter { display.visibleTabs.contains($0) }
    }

    mutating func setVisible(_ tab: PlotTab, _ visible: Bool) {
        var tabs = Set(visibleTabs)
        if visible { tabs.insert(tab) } else { tabs.remove(tab) }
        guard !tabs.isEmpty else { return }
        display.visibleTabs = PlotTab.allCases.filter(tabs.contains)
        if !tabs.contains(display.initialTab) { display.initialTab = display.visibleTabs[0] }
    }

    func validationError(maximumThreshold: Int) -> String? {
        let t = timing
        for (name, start, end) in [("Sum", t.sumStart, t.sumEnd), ("Window A", t.aStart, t.aEnd),
                                   ("Window B", t.bStart, t.bEnd)] {
            if !start.isFinite || !end.isFinite || start >= end {
                return "\(name) needs a finite start time before its end time."
            }
        }
        guard (1...maximumThreshold).contains(zeroBinThreshold) else {
            return "Choose a zero-bin threshold between 1 and \(maximumThreshold)."
        }
        let d = display
        guard d.timeResolutionMS.isFinite, d.timeResolutionMS > 0 else { return "Time bins must be positive." }
        guard d.xBins >= 0, d.yBins >= 0 else { return "Choose zero or more bins for each axis." }
        guard d.overlayWidth.isFinite, d.overlayWidth > 0 else { return "Overlay borders need a positive width." }
        guard [d.overlay2DColor, d.overlay1DColor, d.overlayIntersectionColor,
               d.overlayInhibitory2DColor, d.overlayInhibitory1DColor, d.overlayInhibitoryIntersectionColor]
            .allSatisfy({ $0.count == 7 && $0.first == "#" && $0.dropFirst().allSatisfy(\.isHexDigit) })
        else { return "Enter each overlay color as #RRGGBB." }
        guard d.tuningBins > 0, d.tuningSigmaDegrees.isFinite, d.tuningSigmaDegrees > 0 else {
            return "Tuning bins and Gaussian width must be positive."
        }
        guard tuningSession > 0 else { return "Choose a tuning session starting at 1." }
        do { try SavedRFResult.validateLayoutPattern(d.rfResultLayoutPattern) }
        catch { return error.localizedDescription }
        return nil
    }
}
