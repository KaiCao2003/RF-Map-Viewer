# RF Map Viewer for macOS · SwiftUI

[Swift 1.12.10](https://github.com/KaiCao2003/RF-Map-Viewer/releases/tag/swift-v1.12.10)
runs on Apple silicon with macOS 15 or later. See the
[comparison with Python 1.12.10](PARITY.md) for feature coverage, runtime
requirements and verification.

## Documents and comparison

- Open a current-schema RF map (`.rfmap` containing JSON or indexed NPZ, or
  `.json`) from Finder, Welcome or **File → Open RF Map…**. The extension alone
  does not establish compatibility. Use **File → Attach Tuning Curve…** for
  `.tc` / JSON and **File → Attach Probe Positions…** for `.probe` / CSV.
  You can also drop files onto a document. **Clear Tuning Curve** clears it
  from the next figure snapshot.
- **Open Recent** and Welcome share the last 20 RF paths with Python on this Mac.
  The first run imports macOS recents. **Clear Recent Documents** clears history
  and leaves the files in place. **File → Welcome to RF Map Viewer** brings
  Welcome back.
- Open **Settings** (⌘,) from Welcome or a document. General, RF Map, Waveform,
  Tuning Curve, Sync and Paths use a draft until you choose **Save Defaults**.
  Choose **Tab** under **Open RF maps in** to group new documents in one window.
- Press ⌘T to open a map beside the current tab. Drag native tabs to reorder
  them. Control-Tab and Control-Shift-Tab move between documents. ⌘1–8 select
  by position and ⌘9 selects the last tab. The tab strip provides named,
  colored groups that can be collapsed and reopened.
- **Sync all windows** links open documents and new ones. Install **Window
  Sync** for selected groups. Settings control what to share. Bar and square
  stimuli can keep different overlay layers. Install **Fast Switch** to move
  between a matching ON/OFF pair at the same recorded cluster with ⌘J.

## Optional utilities

Open **Utilities → Manage Add-ons…** to install, update or remove an extension.
**Sources** lists the official catalog, subscriptions and installed packages.
**Open Local Catalog…** installs packages from an offline folder containing
a schema 3 catalog and its ZIPs. Swift and Python for macOS share receipts,
packages and remote subscriptions.

The current official catalog uses API 7. These workflows run in Swift.

- **Autocorrelogram** follows the current unit or opens on its own. Choose a
  sorting folder and Open Ephys session for standalone use. **Cross-correlogram**
  compares two or three ordered units. Both support PNG, PDF and SVG export.
- **Generate Probe and Waveform Files** reads Kilosort data and an optional raw
  AP recording. Select a destination, probe name and desired outputs. Existing
  outputs are protected. The generator can be cancelled while working.
- **File Labels** shows automatic tags and editable custom labels. **Back up
  the RF file before saving.** Saving updates only the `rfmapFileLabels`
  field. Removing the add-on leaves saved labels in place. A changed file
  requires reopening or reloading before another edit.
- **Window Sync**, **Fast Switch**, **Advanced Output** and **Annotate ROI**
  use the document, figure and selection controls described here.

**Detect RF** opens the analysis editor from the full Python desktop runtime.
It follows the current unit and RF range. The preview supports whole-map,
bottom-two-row and Gaussian results, centers and overlap. Switching to A − B
clears the preview. Swift checks for a compatible installed runtime and asks
before downloading one to Application Support. API 7 commands require Python
viewer 1.12.8 or newer with native utility-context support. Third-party Python
commands also run in a separate process.

### ROI selection

After installing **Annotate ROI**, open it from Utilities. **Change…** opens
or creates a named region. The viewer remembers the last name and its case.
Draw a loop around units to add them or toggle an ID directly. The annotation
view includes sorted units absent from the RF file. **Undo**, **Clear Selection**,
depth zoom and the HD-class checkboxes refine the selection. Hover displays
the unit ID and physical coordinates in µm.

**Save ROI** writes `session/data/<name>_unit.npy`. Saving merges your additions
and removals with the latest saved selection, preserving changes from other
windows and probes. The file uses the structured NumPy dtype
`[("probe", "<U16"), ("unit_id", "<i8")]`. The label `adn` also reads legacy
`adn_neuron.npy` selections. The first save carries their other probes into the
named selection file.

Matching documents refresh their selection after a save. Closing the editor
or replacing its recording prompts for unsaved edits. **View → Only <name>**
filters unit navigation, probe points, companion views and figure exports by
the current ROI. Export metadata includes the label, probe and selected IDs.

## Display and input behavior

- RF Hz uses `counts / (stimulusPresentationCounts × response-window seconds)`.
  Files without presentation counts remain viewable in Spike count mode.
- **RF Results** reads saved 1D/2D excitatory/inhibitory masks and centers, using
  the same plot geometry as RF. **Reload** (Command+R) rereads the RF document
  and companions while preserving the selected unit and display controls.
  Indexed reloads prioritize the selected unit, keep compatible units visible
  while loading and roll back the whole replacement on failure.
- Kind directories such as `regular/regular_261019_1.rfmap` use the adjacent
  `rf_2d_ext.npz`, `rf_1d_ext.npz`, `rf_2d_inh.npz` and `rf_1d_inh.npz` results.
  Settings provide a configurable directory pattern. A missing current result
  never silently substitutes an older source-named sidecar. Recorded coordinates
  must match the open RF grid, including their order.
- **RF overlap** independently toggles excitatory 1D/2D and inhibitory 1D/2D
  outlines on their native bins. Each polarity has its own 1D, 2D and intersection
  colors. Inhibitory outlines are dashed. Choose individual bin borders or
  region outlines in Settings. Legends show only markers present on the plot.
  **Shift+1 / Shift+2** toggle excitatory 1D / 2D. **Shift+0** hides or restores
  the overlay without clearing layer choices. Visibility and layers are remembered.
  Saved results support multiple centers within a nonempty mask.
- Saved settings control RF display defaults, visible/initial tabs, and HD plot
  style, bins, smoothing, arrangement and shared scale. **Inspector** provides
  selected-cell information and saved-result parameters, QC and provenance.
  Saved baseline mean/SD and numerical Hz thresholds retain their processing
  labels. Legacy computed values require supported provenance, and shared
  baselines require matching provenance and numerical values. Projected 1D
  summaries use the original 2D settings to verify detection QC.
- Missing companion panes start folded. Loading data opens them unless manually
  folded. HD readers accept classes 0–3, columnar and nested tuning documents,
  and legacy rate-only files without inventing observations.

HD tuning uses clockwise RF angles in the viewer and exported figures.
RF −90° matches HD 270°, RF 90° matches HD 90°, and 0° matches 0°. HD line
plots center on 0° without mirroring rates. Polar plots use 0° north and
increase clockwise. Stored tuning-curve angles remain unchanged.

Waveform discovery stops at the filesystem root for Finder file-reference URLs,
preventing the loading freeze caused by repeatedly walking past that root.
JSON and indexed RF maps may omit the descriptive count/occupancy definitions
and occupancy size marker, matching Python. Explicit conflicting values remain
errors, and raw counts, occupancy values, and actual dimensions remain validated.

The viewer handles nonuniform time-bin grouping, preserves missing exposure
through every smoothing pass, and aligns colored RF ranges and RGB intensity
with Python in the viewer and exported figures. Escape closes waveform zoom,
then clears probe filtering, then restores the full timeline. Temporal results
are reused across Delay/RGB and floor changes. Progressive unit loading updates
the cached list incrementally and resolves unit IDs through a lookup table.
See the [parity report](../release/python-swift-parity-1.10.1.md) for cases and impact.

Version 1.10.0 introduced the current raw-count/occupancy RF schema. In addition to
the RF tensor, axes, and time edges, every RF map must contain the following fields.

- `occupancyTimeSec` matching the tensor's `[nY, nX]` spatial dimensions.
- `responseUnits == "spike_count"` and `responseNormalization == "none"`.

When supplied, `occupancyTimeSecSize` must equal `[nY, nX]`,
`spikeCountDefinition` must equal
`"each_qualifying_trial_contributes_once_per_final_spatial_bin"`, and
`occupancyTimeDefinition` must equal
`"sum_of_qualifying_trial_durations_per_final_spatial_bin"`.

`unitsSpikeCounts` must contain finite, non-negative integer counts. Files from
the earlier presentation-count/normalized RF schema and all-zero
occupancy maps are rejected. MATLAB's scalar encoding
is accepted only for a declared singleton `unitPool`, spatial axis, or 1-by-1
occupancy map. Its one-dimensional encoding
is accepted for 1-by-N and N-by-1 occupancy maps, disambiguated by the declared
shape.

The viewer also opens indexed version-2 NPZ `.rfmap` files, detected by
signature. The native ZIP/NPY reader validates shared metadata and the first
unit before displaying the map. Remaining units are cached on a worker. The
bottom-right progress bar reports cached units, navigation prioritizes the
latest uncached selection, and failed reads preserve loaded units with a Retry
button. Closing or replacing a document cancels pending work. Figure Composer
becomes available after the complete unit cache is ready. No Python runtime is
used for indexed input.

Press `-` or use **View → Subtract RF Windows (A − B)** to subtract two
independent, half-open response windows. The initial A/B windows are 80–160 ms
and 0–80 ms. Each window pools counts and response exposure and applies smoothing before
subtraction. A − B uses a symmetric blue–white–red scale in both layouts and exports.
Blue marks a lower response in A, red a higher response, white zero, and gray missing data.
Sum uses the selected sequential palette (gray by default).
Sum and difference modes restore their own last-used windows. **Save timing
defaults** under Display saves both modes and B for new windows and Reset.
Sync and Figure Composer preserve both windows. Sum CSVs leave B blank.
The zero-bin filter uses A. Timeline and Delay/RGB retain their own axes.

`D` shows/hides Display Options. `Command+Shift+.` shows/hides quality-filtered
units without resetting other controls. `Shift+,` makes time resolution
coarser and `Shift+.` finer by one source bin. Plain keys preserve text editing
and modified shortcuts. Delay/RGB derives peaks from spatially pooled and
smoothed count histograms, accounts for bin duration, and retains the first
equal peak. RGB distinguishes black zero response from gray missing occupancy.
Waveform navigation maintains one active read plus the latest pending unit.

Mean firing rate is available when the RF document has presentation counts.
Spatial reduction and smoothing pool counts and presentation-based exposure
independently before division. Each response window and Timeline frame uses its
actual duration, including nonuniform time bins. Occupancy describes stimulus
display time. Raw spike count remains available when presentation counts are absent.

The viewer independently loads read-only probe positions, an exact positive
HD tuning session
(default `1`, with no fallback to another session), and schema-v4 local-average
waveforms. Probe drag-selection filters units, HD line/polar views follow the
selected unit, and the compact waveform supports Same x column / Same shank
selection plus double-click enlargement. Figure Composer includes all three
companions and applies per-unit or shared symmetric amplitude limits.
Press `P` to toggle rectangular/polar spatial plots and `Shift-P` to cycle the
palette.

The zero-spike filter is on by default with a threshold of one bin.
It evaluates Sum or window A on the source
`y × x` grid before display rebinning or smoothing. Timeline views keep their
independent full time axis. Synced windows navigate the sorted union of the
units that pass each window's filter. Probe rows containing the explicit
`nan,nan` missing-position sentinel remain valid units but do not create a
spatial marker.

Document decoding runs on a cancellable worker, with cancellation checks during
count decoding and validation. Window titles use only the source filename and
`RF Map Viewer`. Bounded temporal count and spatial occupancy caches reuse the
same grouped data for timeline and delay views. Counts beyond the exact integer
range of a `Double` prefix retain compensated slice summation. Changing the 2-D
RF plot range does not trim the timeline's full time axis.

Singleton-y Cartesian maps keep a `30:7` footprint, and the sole Polar row spans
seven radial units in main views, RGB maps, timelines, hit testing, selection,
and figure exports. Multirow geometry is unchanged.

## Exporting figures and data

**File → Export Displayed CSV…** (⇧⌘E) works without an add-on. Each row
describes one displayed RF cell with its coordinates, value, grouping, window
and display settings. Missing values are blank. The exporter protects recording
inputs in open and loading documents, including file aliases.

Install **Advanced Output** for **File → Export Figures…** (⌘E). The native
composer freezes the eligible units, RF data, companions and display settings.
Additional providers can supply an initial page and style through the
[output workspace contract](../contracts/output-workspaces.md).

- Choose units and add pages. Move or resize plots on the grid. Option-↑/↓
  reorders pages. The preview follows its own unit and uses that unit’s scale.
- **Normalize per unit** is on by default. Turn it off for shared RF and
  waveform limits across exported units. A − B always uses symmetric limits.
- Save a layout with ⌘S and restore it with ⇧⌘L. Python and Swift share
  `.rfmlayout` files. Loading checks the axes and preserves your current
  recording, unit selection and companions.
- Choose **Detailed** or **Slides / poster** and export to PDF, PNG or SVG.
  Single-panel slides get a narrow white margin. Multi-panel pages keep their
  spacing. The manifest or PDF metadata records the source, companions,
  filters and rendering recipe. Wait for export to finish or cancel it before
  closing the composer or quitting.

## Opening files and utilities from Terminal

On an authorized Mac, use the executable in the app bundle or the Swift
build directory. The following examples use synthetic filenames.

```sh
viewer="dist/RF Map Viewer.app/Contents/MacOS/RFMappingSwiftUI"
"$viewer" recording.rfmap
"$viewer" --self-test recording.rfmap
"$viewer" --install-addon catalog/addons-api7.json advanced_output
"$viewer" --utility acg
"$viewer" --utility roi --rf recording.rfmap --probe positions.probe --channels channels.csv --tuning curve.tc
```

`--self-test` validates an RF file and reads each indexed unit without opening
the viewer or writing the recording. `--install-addon` uses the selected local
catalog and its sibling ZIP, verifies the checksum and records the publisher.
`--utility` requires an installed command. Explicit companion options apply to
ROI only. Finder and the command line can use the same open document workflow.

## Development and packaging

Use a Mac with Swift 6, the macOS 15 SDK or newer, and Go 1.25 or later
for the packaged updater. Follow the repository’s host and data rules before
running project code. From the Swift directory on an authorized Mac, run

```sh
swift test
swift test -c release
swift run RFMappingSwiftUI
script/build_macos_app.sh
```

The release build writes an app, ZIP and checksum under `dist/`. To build
a separate candidate under `dist/preview/`, pass `--preview VERSION BUILD`. Use the
[release guide](../release/README.md) for signing and publishing. The
packaged app enables **Auto Update** by default. The app menu and **Settings
→ General** let you disable it or check for a newer Swift release.

The viewer starts at Welcome without bundled RF data. Never include recording
inputs in a distributable app.
