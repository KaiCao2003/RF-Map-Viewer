# Swift 1.12.10 compared with Python 1.12.10

The reference is the macOS viewer source at `python-v1.12.10` (`9df4856`).
The [Swift guide](README.md) covers installation, controls and packaging.

## Feature coverage

| Workflow | Swift behavior |
| --- | --- |
| Open and reload | JSON and indexed NPZ, shared recent files, Finder and Terminal launches, tabs, groups, current-unit-first reload and rollback on later failures |
| RF and Timeline | Counts, exposure-based Hz, Sum and signed A − B, spatial pooling and smoothing, irregular time bins, Delay/RGB, cartesian and polar layouts, missing-data hatching |
| Results and Inspector | Saved masks, visible-only legends, outline style, centers, projected 1D QC, baseline and threshold information, configurable result paths |
| Compare | Sync all, selected Window Sync groups, per-stimulus layer choices, Fast Switch by recorded cluster |
| Companions | Exact tuning session, manual replacement and clearing, probe region selection, waveform channel modes and native file generation |
| ROI and File Labels | Native editors, confirmation before writes, merged ROI edits, label-only changes, updates across matching windows |
| Timing tools | Linked and standalone ACG, ordered two- or three-unit CCG, PNG, PDF and SVG |
| Export | Displayed-cell CSV with recording protection, frozen Figure Studio documents, shared or per-unit scales, layout interchange, grid editing, slides and poster margins |

Eight current official packages use native features. **Detect RF** runs in the
full Python desktop runtime and exchanges selection and overlay coordinates
with Swift. The analysis package owns the computation and saved detection
files. The viewer has no dependency on a sibling analysis checkout.

The Swift installer understands catalogs through API 7. Third-party Python
commands run in their own Python process. Live Python workspace event handlers
do not run inside SwiftUI. Native output providers supply the
[`output.json` recipe](../contracts/output-workspaces.md). Use PDF when vector
output is needed. Swift SVG exports embed rendered image data.

## Verification

The [Swift suite](Tests/RFMappingSwiftUITests) passed all 321 tests in both
Debug and Release. The selected Python reference suites had 666 passes and
seven skips for Cocoa, Tk 9 and Windows-specific behavior. Cross-language
checks used synthetic data and a separate Python 1.12.10 environment.

| Check | Result |
| --- | --- |
| RF display calculations | 240 combinations over five synthetic recordings. All 15,169 comparisons matched to within 4.3 × 10⁻¹⁴. |
| CSV and layouts | 125 displayed cells across 20 CSVs matched on common fields, allowing for paths and floating-point precision. Python read and round-tripped 20 Swift layouts. |
| Spike timing | 20,169 ACG and 2,532 CCG rate values matched Python within 10⁻¹² Hz. |
| Generated companions | 34 files for seven units. All 81,045 table values matched Python. |
| File Labels | Python reopened JSON and compressed indexed edits. Bytes outside the edited label field and the other archive member contents were preserved. |
| ROI | Python read Swift’s structured NumPy selection. Concurrent edit, undo and unsaved close behavior are covered by native checks. |
| Detect RF | A Swift selection went to Python on the configured Linux host. Whole-map, bottom-two-row and Gaussian previews returned to the Swift rectangular and polar views. Stale and A − B previews were rejected. |

App checks on macOS used an isolated profile and synthetic recording paths.
They covered Welcome, Settings, tab navigation, two-way Sync, ON/OFF switching,
utility windows, ROI close confirmation, File Labels and Figure Studio dialogs.
The packaged viewer exported two PDF pages each for three units in the
expected order. The color scale and cell boundaries were also checked in a
rendered PDF at three sizes.
No lab recordings were used. The installed Python desktop application on the
Mac was not launched. The cross-process check used the reference host for
the Python half of Detect RF.
