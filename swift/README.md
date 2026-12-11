# SwiftUI Viewer 1.11.2

The packaged app enables **Auto Update** by default. In the app menu or in
**Settings → General**, turn it off or choose **Check for Updates…**. A newer
Swift release downloads in the background. Choose **Update Now**, **Update
on Quit**, or **Skip This Version**. The package builder requires Go 1.25 or later.

This is the native SwiftUI implementation for macOS 15 on Apple silicon. It
parses RF/HD/probe files natively. RF mapping files
use `.rfmap` (legacy JSON or indexed NPZ), tuning curves use `.tc` (JSON schema), and spike
positions use `.probe` (CSV schema). `.json` and `.csv` remain filename aliases,
but an RF map's extension never enables an older schema. RF maps are primary
documents; tuning and probe files are attached
to a loaded RF map in the figure composer so recorded unit IDs can be matched.

## Optional utilities

Open **Utilities → Manage Add-ons…** to install, update or remove an extension. **Sources** lists the official catalog, subscriptions and installed packages. **Open Local Catalog…** installs packages from an offline release folder containing a schema 3 catalog and the corresponding ZIPs. Swift and Python for macOS share the same receipts, packages and remote subscriptions.

Install **Advanced Output** for Figure Studio. **File → Export Figures…** captures the selected RF document’s data, unit filters, companion files and display settings before opening the native composer. Additional installed output providers can supply their own initial figures and page style. The built-in matrix CSV export is available independently. See the [output workspace contract](../contracts/output-workspaces.md).

The native viewer opens Python-based utilities using the full Python viewer runtime. If a compatible runtime is missing, Swift shows the download size and asks before installing it in Application Support. The selected utility then runs offline. For document-linked ACG and live Detect RF, install a matching Python build that declares native utility-context support. Development builds can sit beside the Swift app as `RF Map Viewer.app`. The native viewer can also use a compatible registered app or an explicitly chosen local build.

### ROI selection

Choose **Utilities → Annotate ROI…** after installing the ROI add-on. Enter a
region name, then draw around units in the probe view. The viewer remembers the
last region name, including its capitalization, across launches. The annotation
view includes sorted units absent from the loaded RF file. **Undo**, **Clear
selection**, **Depth zoom**, and the HD-class checkboxes refine the selection.
Unit hover displays the ID and physical x/y coordinates in µm.

**Save ROI** writes `session/data/<name>_unit.npy`. Saving replaces the current
probe’s IDs and preserves the other probes. The file uses the structured NumPy
dtype `[("probe", "<U16"), ("unit_id", "<i8")]`. The label `adn` also reads
legacy `adn_neuron.npy` selections. The first save carries their other probes
into the named selection file.

Return to Swift or reload the document to see selections saved in the add-on.
**View → Only <name>** filters unit navigation, probe points, companion views,
and figure exports by the current ROI. Figure export metadata stores the label,
probe, and selected IDs.

## Display and input behavior

The current source includes the Python 1.11.18 viewer behavior below.

- RF Hz uses `counts / (stimulusPresentationCounts × response-window seconds)`;
  files without presentation counts remain viewable in Spike count mode.
- **RF Results** reads saved 1D/2D excitatory/inhibitory masks and centers, using
  the same plot geometry as RF. **Reload** (Command+R) rereads the RF document
  and companions while preserving the selected unit and display controls.
  Failed replacements retain the previous usable data.
- Kind directories such as `regular/regular_261019_1.rfmap` use the adjacent
  `rf_2d_ext.npz`, `rf_1d_ext.npz`, `rf_2d_inh.npz` and `rf_1d_inh.npz` results.
  Settings provide a configurable directory pattern; a missing current result
  never silently substitutes an older source-named sidecar. Recorded coordinates
  must match the open RF grid, including their order.
- **RF overlap** independently toggles excitatory 1D/2D and inhibitory 1D/2D
  outlines on their native bins. Each polarity has its own 1D, 2D and intersection
  colors; inhibitory outlines are dashed. Border width is configurable.
  **Shift+1 / Shift+2** toggle excitatory 1D / 2D; **Shift+0** hides or restores
  the overlay without clearing layer choices. Visibility and layers are remembered.
  Saved results support multiple centers within a nonempty mask.
- Saved settings control RF display defaults, visible/initial tabs, and HD plot
  style, bins, smoothing, arrangement and shared scale. **Inspector** provides
  selected-cell information and saved-result parameters, QC and provenance.
  Saved baseline mean/SD and numerical Hz thresholds retain their processing
  labels. Legacy computed values require supported provenance, and shared
  baselines require matching provenance and numerical values.
- Missing companion panes start folded; loading data opens them unless manually
  folded. HD readers accept classes 0–3, columnar and nested tuning documents,
  and legacy rate-only files without inventing observations.

The existing Swift Figure Composer remains available.

Version 1.10.3 aligns HD tuning with clockwise RF angles in the viewer and
exported figures: RF −90° matches HD 270°, RF 90° matches HD 90°, and 0° matches
0°. HD line plots center on 0° without mirroring rates; polar plots use 0° north
and increase clockwise. Stored tuning-curve angles remain unchanged.

Launching without a document now opens a compact welcome window. Choose
**Open RF Map…** or double-click a recent document; the native file picker opens
only when requested. **File → Open Recent** and the welcome list use macOS's
`NSDocumentController` history. **Clear Recent** clears that list without changing
the files. **File → Welcome to RF Map Viewer** brings the welcome window back.
A missing or unreadable recent document leaves the welcome window available.
The welcome window hides once an opened document is ready. Each RF document has
its own resizable window with a normal title bar.

Version 1.10.2 opens Finder/Launch Services document URLs directly in the
initial window instead of showing the file picker. Later external opens create
independent windows. The welcome window above replaces the original automatic picker.
Waveform discovery stops at the filesystem root for Finder file-reference URLs,
preventing the loading freeze caused by repeatedly walking past that root.
JSON and indexed RF maps may omit the descriptive count/occupancy definitions
and occupancy size marker, matching Python. Explicit conflicting values remain
errors, and raw counts, occupancy values, and actual dimensions remain validated.

Version 1.10.1 fixes nonuniform time-bin grouping, preserves missing exposure
through every smoothing pass, and aligns colored RF ranges and RGB intensity
with Python in the viewer and exported figures. Escape closes waveform zoom,
then clears probe filtering, then restores the full timeline. Temporal results
are reused across Delay/RGB and floor changes; progressive unit loading updates
the cached list incrementally and resolves unit IDs through a lookup table.
See the [parity report](../release/python-swift-parity-1.10.1.md) for cases and impact.

Version 1.10.0 requires the current raw-count/occupancy RF schema. In addition to
the RF tensor, axes, and time edges, every RF map must contain:

- `occupancyTimeSec` matching the tensor's `[nY, nX]` spatial dimensions;
- `responseUnits == "spike_count"` and `responseNormalization == "none"`.

When supplied, `occupancyTimeSecSize` must equal `[nY, nX]`,
`spikeCountDefinition` must equal
`"each_qualifying_trial_contributes_once_per_final_spatial_bin"`, and
`occupancyTimeDefinition` must equal
`"sum_of_qualifying_trial_durations_per_final_spatial_bin"`.

`unitsSpikeCounts` must contain finite, non-negative integer counts. Files from
the earlier presentation-count/normalized RF schema are rejected rather than
converted, and an all-zero occupancy map is rejected. MATLAB's scalar encoding
is accepted only for a declared singleton `unitPool`, spatial axis, or 1-by-1
occupancy map. Its one-dimensional encoding
is accepted for 1-by-N and N-by-1 occupancy maps, disambiguated by the declared
shape.

Version 1.10.0 also opens indexed version-2 NPZ `.rfmap` files, detected by
signature. The native ZIP/NPY reader validates shared metadata and the first
unit before displaying the map; remaining units are cached on a worker. The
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
Pair Windows, displayed CSV, and Figure Composer preserve the mode and both
windows. The zero-bin filter uses A; timeline and Delay/RGB retain their full
independent axes.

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

The main viewer discovers and independently parses the same read-only
companions as Python: probe positions, an exact positive HD tuning session
(default `1`, with no fallback to another session), and schema-v4 local-average
waveforms. Probe drag-selection filters units, HD line/polar views follow the
selected unit, and the compact waveform supports Same x column / Same shank
selection plus double-click enlargement. Figure Composer includes all three
companions and applies one symmetric microvolt scale across its selected units.
Press `P` to toggle rectangular/polar spatial plots and `Shift-P` to cycle the
palette.

The Python-compatible native zero-spike filter is enabled by default at a
threshold of one bin. It evaluates the current 2-D RF sum window on the source
`y × x` grid before display rebinning or smoothing; timeline views keep their
independent full time axis. Paired windows navigate the sorted union of the
units that pass each window's filter. Probe rows containing the explicit
`nan,nan` missing-position sentinel remain valid units but do not create a
spatial marker.

Document decoding runs on a cancellable worker, with cancellation checks during
count decoding and validation. Window titles use only the source filename and
`RF Map Viewer`. Bounded temporal count and spatial occupancy caches reuse the
same grouped data for timeline and delay views; counts beyond the exact integer
range of a `Double` prefix retain compensated slice summation. Changing the 2-D
RF plot range does not trim the timeline's full time axis.

Figure Composer freezes the eligible unit set and all read-only scientific
inputs when it opens. RF Cartesian/Polar pages share one scalar range across
the selected units, waveform pages share one symmetric microvolt range, and
preview/final rendering use the same frozen payloads. PDF, PNG-directory, and
SVG-directory exports record the RF source, companions, filter, rendering
recipe, and output integrity in the versioned manifest or PDF metadata.

Singleton-y Cartesian maps keep a `30:7` footprint, and the sole Polar row spans
seven radial units in main views, RGB maps, timelines, hit testing, selection,
and figure exports. Multirow geometry is unchanged.

```sh
cd ~/Developer/rfmapping_gui/swift
swift test
swift run RFMappingSwiftUI
```

To build the signed/ad-hoc `.app` bundle on a compatible macOS host:

```sh
script/build_macos_app.sh
```

A `data/` directory is optional. Without bundled RF data, the application
starts empty and opens current-schema `.rfmap` or `.json` files through the
normal document picker/Finder flow.
