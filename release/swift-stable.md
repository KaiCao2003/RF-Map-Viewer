## Swift 1.12.10

**Apple silicon · macOS 15 or later · build 112010**

- Compare recordings in grouped tabs, switch between matching ON and OFF units, and sync windows with separate overlay choices for each stimulus.
- Reload the current unit first. If a later unit fails to load, the viewer restores the previous document and its companions.
- Inspect missing RF bins, signed A − B maps, visible overlay legends and saved detection thresholds. RF rates use stimulus presentation counts and the response window.
- Annotate ROIs, edit file labels, generate probe and waveform files, and plot auto- and cross-correlograms directly in Swift.
- Save and reopen Figure Studio layouts across both desktop viewers. Export PDF, PNG or SVG with shared or per-unit scales. Use PDF for vector output.

### Installation and add-ons

Download `RF_Map_Viewer-1.12.10-swift-macos-arm64.zip` and verify it with
`SHA256SUMS-swift-1.12.10.txt`. The app is ad-hoc signed and has no Apple
notarization. If you keep both desktop viewers, put them in separate folders.
Both bundles are named `RF Map Viewer.app`.

Use **Utilities → Manage Add-ons…** to install or update individual tools.
Eight official add-ons run natively. **Detect RF** uses a compatible full
Python viewer runtime for analysis. Swift asks before downloading it if needed.
Back up the RF file before saving **File Labels**. This editor updates the
`rfmapFileLabels` metadata inside the selected recording.

[Swift guide](https://github.com/KaiCao2003/RF-Map-Viewer/blob/swift-v1.12.10/swift/README.md) · [Comparison with Python 1.12.10](https://github.com/KaiCao2003/RF-Map-Viewer/blob/swift-v1.12.10/swift/PARITY.md)

## Previous releases

Swift 1.11.2 (build 111002).

- The app checks GitHub’s Swift, add-on catalog, and Python runtime tags independently. A newly published stable release can appear as soon as its assets are ready.
- Checking the catalog keeps the current utility selection. Use **Utilities → Manage Add-ons…** to install or update individual tools.

Previous release, Swift 1.11.1 (build 111001).

- Auto Update checks GitHub for new Swift releases, downloads the app in the background and installs on quit. The app menu also provides manual checks and the update prompt can skip a version.

- Install utilities from **Utilities → Add-ons…**. ROI labels persist and selections save to `<name>_unit.npy`. Utilities run in the shared Python viewer runtime. If it is missing, the app shows the download size and asks before installing it.

Previous release, Swift 1.11.0 (build 111000).

- Align RF/HD display and presentation-based Hz with Python 1.11.18.
- Add current RF result directories, saved baseline statistics and numerical thresholds in Inspector; reject results with mismatched coordinates.
- Reload RF and companions while preserving viewer controls, and remember overlay visibility independently of checked layers.
- Move ADN annotation to Utilities and add HD-class colors and selection filters.

Swift 1.11.0 did not include CCG or the newer Figure Studio and PDF features.
