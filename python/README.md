# Python RF Map Viewers

This directory contains the Python/Tk RF Map Viewer `1.12.10`, launched by
`rfmapping_gui.py` or the installed `rfmapping-viewer` command. The separate
Free-Moving alpha and its HDF5 Square/Bar, 3D-sphere, and exposure-QA paths have
been retired. The offline session/EBC HTML report script remains available.

Choose **Help → Support Documentation** to open the [online user guide](https://research.kaicao.me/rfmapping/help) in your browser.

## User Guide — Stable RF Map Viewer

This guide is for the Python/Tk RF Map Viewer. It walks through a
typical session from opening an RF map to inspecting units and exporting the
current view.

**At a glance:** open an RF map, choose a unit, select an RF time window, then
use the RF, Delay / RGB, or Timeline view to inspect the response, or RF Results
to inspect saved detections. Companion
files add probe positions, head-direction tuning, and local waveforms. Viewing
and exporting leave the RF file intact. Saving in File Labels writes only the
custom label metadata.

### Contents

- [Open an RF map](#open-an-rf-map)
- [Find your way around](#find-your-way-around)
- [Choose units and use the Probe layout](#choose-units-and-use-the-probe-layout)
- [Read the views](#read-the-views)
- [Set the response window and display](#set-the-response-window-and-display)
- [Add head-direction and waveform companions](#add-head-direction-and-waveform-companions)
- [Compare ON and OFF maps](#compare-on-and-off-maps)
- [Sync all documents or a tab group](#sync-all-documents-or-a-tab-group)
- [Export data and figures](#export-data-and-figures)
- [Install utilities](#install-utilities)
- [Autocorrelogram (ACG)](#autocorrelogram-acg)
- [Cross-correlogram utility](#cross-correlogram-utility)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [When something is unavailable](#when-something-is-unavailable)

### Open an RF map

1. Launch **RF Map Viewer**. If no document is supplied, a nonmodal welcome
   window shows **Open…** above the recent recording list. Use the arrow keys
   to select a recording and Return to open it. **Utilities → Add-ons…** is available here before opening a recording.
2. Choose a current RF mapping document (.rfmap or .json). You can also use
   **Open…** in the toolbar or **File → Open RF Map…** to open another recording.
3. Wait for the first unit to appear. Large indexed .rfmap archives show a
   cache indicator while later units load. You can inspect units as they
   become available; **Export…** becomes available after the archive cache
   finishes. If caching reports an error, use **Retry**.

By default each RF map opens in its own window. Choose **Tab** under **Settings → General → Open RF maps in** to open files in the current window. The **+** beside the document tabs always opens a file in a new tab. Each tab retains its unit, plot and display settings. Right-click a tab to create or join a named color group. Click a group name to fold or expand it, or right-click it to edit its name and color. Drag a tab onto another to reorder it and join its group. The down arrow lists every open tab with its full path. Groups last for the current session.

Use **File → Reload Current Document** (**⌘R**) after updating a recording's
files. The current unit and display controls stay selected, with a separate
progress bar at the bottom right. Indexed RF maps reload the current unit first,
then alternate through its left and right neighbors to both ends. Previously
loaded unit plots remain available until their replacements arrive. JSON RF,
tuning curves, probe geometry, waveforms, and saved RF results are replaced
after their full read; a failed read keeps the previous display. Changed RF
coordinates or time bins require a complete RF load before replacement.

Open a recent RF map from the welcome window or **File → Open Recent**.
The viewer remembers the last 20 distinct files in your user profile on Windows
and macOS. On the first run with this history, it imports available macOS recent
documents. Newly opened files also appear in the macOS system history when enabled.
**Clear Recent** clears that history without changing the files.
On macOS, **Close Window** and **Close All Windows** keep the app running.
Click its Dock icon or launch it again with no open windows to show Welcome.
Quit RF Map Viewer to exit the app. An open Cross-correlogram utility remains
available when its RF document closes. A missing or unreadable recent file
returns to the welcome window.

The viewer reads the RF data without changing the source file. A version-2
indexed archive can be named .rfmap or .json; the viewer detects its file
signature. Ordinary JSON RF maps remain supported.

### Find your way around

| Area | What it is for |
| --- | --- |
| Top toolbar | Move to the previous or next unit, choose a unit, open another map, or open Figure Composer. |
| Plot controls | Choose the displayed metric, target time width, and RF time window. The controls shown depend on the selected view. |
| Main tabs | **RF**, **Delay / RGB**, and **Timeline** show different summaries of the selected unit. |
| Left sidebar | View the Probe layout, select units by location, and inspect the local waveform. |
| Selected-cell details | Read the selected spatial cell's coordinates, response values, peak interval, and delay. |
| Status bar | See loading, cache progress, and the result of an export. |

From Welcome or an open RF map, choose **View → Settings…** on Windows
(**Ctrl+,**) or **RF Map Viewer → Settings…** on macOS (**⌘,**) to save
defaults for future viewer windows. **Help → About RF Map Viewer** shows
the app version on either screen.
Settings are grouped under **General**, **RF Map**, **Waveform**,
**Tuning Curve**, and **Paths**.

### Choose units and use the Probe layout

Use the unit picker or the left and right toolbar buttons to move between
recorded units. The arrows and **[ / ]** keys do the same. The displayed
cluster ID is the unit's recorded ID; the three-digit index is its position in
the RF file's unit list.

The optional **Hide units with zero-spike RF bins** filter is enabled by
default with a threshold of one. It hides a unit when the number of source
spatial bins with no spikes over the active RF window, or with unavailable
occupancy, reaches the threshold. The count is measured on the original y-by-x grid,
before display rebinning or smoothing. At the default threshold, one such bin
is enough to hide a unit. The filter changes which units are available in the
picker; it does not remove data from the RF file. Toggle it with
**View → Show Filtered Units** (or **⌘⇧.**). Change the threshold in
**Settings → RF Map**; a higher threshold allows units with more zero bins
through. If no units remain, turn the filter off, raise its threshold, or
choose a different RF window.

Probe geometry is optional. Choose **File → Attach Probe Geometry…** or use
**Choose positions.probe or .csv…** in the sidebar. If matching geometry is
available beside the recording, the viewer may discover it automatically.
The Probe view shows channels and units with known positions:

- Drag a rectangle to restrict unit navigation and Figure Composer to units
  in that spatial region.
- Click near a plotted unit to select its nearest visible unit; this also
  clears an active rectangle filter.
- Use **Clear** to remove the region filter. **Esc** also clears it when a
  Probe region is active.

Units without usable positions remain part of the RF data but cannot be
selected by clicking or included by a Probe-region filter.

Install **Annotate ROI** from **Utilities → Add-ons…**. With a recording and
its probe geometry open, launch the tool and choose the ROI name. Draw a loop
to add units, or edit the selection by unit ID. HD class checkboxes control
which points the loop can select. The depth controls help separate dense units.

**Save ROI** writes `session/data/<name>_unit.npy`. Each row records the probe
and unit ID. Saving one probe preserves the others. The viewer remembers the
chosen label for future sessions. Existing ADN annotations can still be read.
Select the ROI filter in **View** to restrict navigation and Figure Studio to
the saved units for the current probe.

### Read the views

**RF** shows the selected unit's spatial response over the RF window. **Mean
firing rate (Hz)** is the default metric; choose **Spike count** to show the
raw count total. Hz divides counts by `stimulusPresentationCounts` times the
selected response-window duration. Spatial grouping and smoothing pool counts
and presentation-based exposure separately. Files without presentation counts
open in Spike count mode and explain why Hz is unavailable.

**RF Results** reads the saved analysis sidecars beside the open RF document.
Choose **2D / 1D / Both** and **excitatory / inhibitory** to inspect the current
unit's saved masks and centers. RF and RF Results share the same plot size,
coordinates, spatial grouping and polar/Cartesian layout, so switching tabs
keeps corresponding bins aligned. Saved 2D centers use crosses; 1D centers use
triangles at the axis edge. Unit matching uses recorded IDs. This tab does not
run detection. Legacy 1D projections require their saved analysis provenance.
Use **Reload** after the analysis producer updates the files.

New analysis outputs keep each source in a kind directory, for example
`ProbeA/regular/regular_261019_1.rfmap`. Beside it, the viewer reads
`rf_2d_ext.npz`, `rf_1d_ext.npz`, `rf_2d_inh.npz`, and `rf_1d_inh.npz`, with
optional `analysis_ext.json` and `analysis_inh.json` for QC and provenance.
The same layout applies to bar, rotation, egocentric, allocentric-pixel-bin,
and free-moving sources. Source-named sidecars remain supported for older
layouts. The layout determines the names; a missing new result does not
cause an older file to be substituted. Independent `unitList_*.npy` files
are not required by the viewer: saved result archives contain the unit IDs.

**Settings → RF Map → Saved RF overlay** adds saved detections to RF as colored
bin borders. Check **Excitatory 2D**, **Excitatory 1D**, **Inhibitory 2D** and
**Inhibitory 1D** independently; all four can be shown together. Excitatory
borders are solid (green/yellow/orange); inhibitory borders are dashed
(purple/cyan/indigo), so both remain visible where they intersect. Set the border
width and colors in Settings. Borders retain the original detection bins when the RF display
combines bins; orange marks only an actual original-bin intersection. The saved
detection interval appears beside the RF response interval.

**Border style** defaults to **Individual bins**. Choose **Region outlines**
to trace the boundary of each detected region, including any holes. The same
style applies immediately to all open documents, including rectangular and polar maps,
RF Results, and the Detect RF preview.

The **RF overlap** switch and checked overlay layers remember their last use
automatically, including after closing and reopening the app. Hiding overlays
keeps the layer selection.

In **Settings → General → Visible tabs**, show or hide RF, Delay / RGB,
Timeline and RF Results. At least one tab must remain visible. The preference
persists and applies to open and new document windows. **Initial tab** selects
the starting page; if that page is hidden, the first visible page is used.

Click a map cell and open **View → Inspector…** to inspect it. **Selection** reports its
spatial indices and positions, value in the selected time bin, value over the
RF window, value over the full time support, peak response and peak interval,
and count-rate peak delay. If display bins combine multiple source cells, the
reported index ranges describe that group. **Saved results** contains detection
parameters, QC, source paths and compatibility diagnostics. Closing Inspector
keeps the document open. On Windows, click either window to bring it in front
while both remain open.

**Saved results** shows the mean, SD, and numerical threshold in Hz for each
selected result layer. Excitatory and inhibitory results with the same saved
baseline share one mean/SD row, followed by their separate thresholds. The
baseline describes the saved analysis window and processing, such as
**Smoothing 1**; changing the current display controls does not change it.
For initial grey-screen detection, a saved SD of zero makes the z-score
undefined. The RF view and Inspector mark the layer **Not testable** and
keep the recorded mean and SD visible in Inspector. A missing result file
and a unit excluded by QC each have their own status.
For older files without saved detector statistics, computed current-source
mean/SD do not reconstruct the original detector statistics. Missing or
unsupported window/reference provenance is shown as unavailable.

**Delay / RGB** summarizes response timing over the full recorded time axis.
The Delay map colors each spatial location by the center of its peak
count-rate interval. Turn on **RGB composite** to encode the selected response
metric in red, count-rate peak delay in green, and temporal entropy in blue.
The RF time window does not crop this view.

**Timeline** pairs a response-over-time summary with small spatial maps for
successive time intervals. Select an interval to move the active time bin, or
select a cell in one of the small maps to inspect that location. Use **↑ / ↓**
to move through time bins. **Esc** or **Navigate → Show Full Timeline Range**
restores the full timeline selection. The Timeline always spans the full
physical time axis, regardless of the RF window.

The selected **Target width** groups adjacent source time bins into wider
intervals. It changes the time detail used by the plotted bins; it does not
discard source data. **Shift+,** makes the width coarser and **Shift+.** makes
it finer, one source bin at a time.

### Set the response window and display

The **RF window** selects the time interval used by the 2-D RF response map
and by the zero-bin unit filter. Its endpoints snap to source-bin edges, and
the ending edge is excluded. The initial Sum window is 0–200 ms when those
times are present in the recording. Use **Reset** to restore the saved default
for the active RF mode.

Choose **Sum** for the response within one window. Choose **A − B** (press
**-**) to compare two windows. The default comparison uses A = 80–160 ms and
B = 0–80 ms. Each window uses the selected metric and spatial display
settings before subtraction. Red means the response was larger in A, blue
means it was larger in B, and white means the two estimates were equal.
Both ends of the scale use the largest absolute displayed difference.
The timeline and Delay / RGB views still use the full time axis.

Open **Display Options** with **D** to adjust the visual layout:

- **X bins** and **Y bins** control how many spatial bins are drawn. Smaller
  numbers combine more neighboring source bins.
- **Smooth** applies spatial smoothing; 0 leaves the map unsmoothed.
- **Palette** selects the Sum map colors (default Gray). A − B uses a fixed
  blue–white–red scale.
- **Polar layout** displays the x dimension around a circle and the y
  dimension along its radius. Press **P** to toggle it.
- **Polar radius** chooses which y direction is placed toward the center.
- **Invert Y** flips the vertical orientation to match a MATLAB display; press
  **F** to toggle it.

Rebinning and smoothing affect the displayed map and its displayed-data
export. They do not rewrite the source counts or occupancy. A zero response
and a location with unavailable occupancy are different. Gray hatching marks
cells with missing data in both Sum and A − B.

### Add head-direction and waveform companions

The RF map is the primary document. Head-direction tuning curves, Probe
positions, and local average waveforms are optional companion data and are
never required to open the RF map.

Automatic waveform and unit-position discovery follows the **RF session**,
independently of the selected Tuning Curve Session. Missing RF companions
remain unavailable even if the HD session has matching unit IDs. A legacy
global positions directory cannot override a known recording's session;
explicitly attaching a position file remains available.

- **HD tuning curve:** the viewer can discover a matching tuning_curves.tc
  or tuning_curves.json, or you can choose **File → Attach Tuning Curves…**.
  Saved HD classes 0–3 are supported; Class 3 appears in the tuning-panel badge,
  and its saved κ cutoff appears in provenance. The viewer browses all RF units
  and does not apply an HD-class selection filter or recalculate classification.
  The **Tuning Curve Session** setting selects the exact positive session
  number used for discovery; it does not silently substitute another session.
  Use **Settings → Tuning Curve** to choose line or polar presentation,
  display-bin count, smoothing, a shared comparison scale, and layout.
- **Local average waveform:** when the matching read-only waveform artifact
  is available, the sidebar shows the selected unit's average signal across
  nearby channels. Use **Settings → Waveform** to show or hide it and choose
  **Same x column** or **Same shank**. Double-click the compact plot to enlarge
  it; double-click again or press **Esc** to close the enlarged view.
- **Probe positions:** attach a matching .probe or .csv position file to
  enable the spatial layout and region selection described above.

If a companion is missing or does not contain the selected unit, the RF map
remains usable. Attach the matching file or continue without that view.

### Compare ON and OFF maps

Install **Fast Switch** from **Utilities → Add-ons…**. Open the ON and OFF
maps for the same recording and probe, then put them in the same named tab
group. A group can span windows and contain several ON/OFF pairs. You can
also compare two ungrouped tabs in the same window.

With either map active, press **⌘J** (or **Ctrl+J**) or choose **Switch to
OFF** or **Switch to ON** in the toolbar. The other map opens at the same
cluster ID. Switching requires one matching counterpart with that cluster
visible. The add-on recognizes the RF export's stimulus condition, including
the `rfmapping_off` folder and ON/OFF filenames.

### Sync all documents or a tab group

With at least two open RF documents, click **Sync all windows** to share unit
navigation, spatial cell, time selection, RF windows and display controls
across all open windows and tabs. New RF documents join while sync is on.
Click **Stop syncing all** to resume independent navigation. Basic sync starts
off and turns off when fewer than two RF documents remain.

In **Settings → Sync**, choose which controls to share. **RF overlay visibility**
shares the **RF overlap** switch. With **RF overlay layers** checked, bar
stimuli default to excitatory and inhibitory 1D, and square stimuli default
to excitatory and inhibitory 2D, even when a 1D result is available.
Adjust the two rows under **RF overlay layers by stimulus** independently.
Changing a layer in a synced bar or square view updates that stimulus's
selection. Each document draws its own saved results. Documents with
unidentified stimuli use the shared selection from the RF Map tab.
The sync controls are checked by default. Saving a newly checked control
shares its current value from the active document with its synced peers.
The same choices apply to named Window Sync groups.

Install **Window Sync** in **Utilities → Add-ons…** to sync each named tab
group independently. To select members, open **Sync…** and Command-click on macOS
or Ctrl-click the documents to include. The active document supplies the
initial view. Tab groups created from the tab strip and from the sync picker
share the same membership, including across windows.

A missing or filtered cluster appears as unavailable in that document. Removing
Window Sync stops group synchronization and restores the **Sync all windows**
button in its off state. The named and colored tab groups remain available for
navigation and Fast Switch.

### Export data and figures

**Export Displayed Data CSV…** (**⇧⌘E**) writes one row for each displayed
spatial cell in the current unit's RF map. The file includes the response
value, x/y indices and positions, value mode and units, occupancy range,
display grouping, time resolution, RF window, smoothing, orientation, palette,
and source identity. It represents the current displayed RF result; it is not
a replacement for the original RF map.

Install **Advanced Output** from **Utilities → Add-ons…**. **Export…** or **File → Export Figures…** (**⌘E**) opens Figure Studio with a frozen copy of the current units and display settings. Matrix CSV remains available directly from the viewer. Local development packages and alternative workspaces use the [output workspace contract](../contracts/output-workspaces.md).

Advanced Output 1.1.0 uses Python API 7 for preview, shared or per-unit limits, and export. The [Swift 1.12.10 viewer](../swift/README.md) reads the same package’s native recipe. Version 1.0.1 remains compatible with older API 6 builds. Extension authors can query the RF values shown in a particular window, read its loaded companion paths, and subscribe to typed window events through the [Python add-on API](../contracts/python-addons.md).

To build a multi-page figure layout:

1. Choose **All** or individual units. The available unit list
   follows the active unit and Probe filters.
2. Choose **PDF**, **PNG**, or **SVG**, then choose a **Figure style**.
   **Detailed** is the default and includes the page title, unit ID, and plot
   settings. Choose **Slides / poster** for white, unboxed panels with the
   axes, units, scales, and curve labels needed to read each plot. A page with
   one plot exports with a narrow white margin, ready to place in a slide.
   Pages with several plots keep the spacing you set in the editor. Add titles
   and captions in your slide or poster layout.
3. Add pages, give each page a clear name, and add the desired plot types.
   Drag a view on the page to move it. Drag its lower-right corner to resize,
   or choose **Small**, **Wide**, **Tall**, **Large**, or **Full** from the
   size menu. Frames snap to a shared grid; neighbouring views move when
   needed to make room. Arrow keys move the selected view. **Arrange**
   fills the page evenly. Each page supports up to nine views. **Option+↑/↓**
   reorders the selected page.
4. Choose the destination and select **Export**. Every selected unit receives
   the same page template. Check the page count and destination reported when
   the export finishes.

On Cartesian maps from the square-stimulus experiments, **Slides / poster**
labels elevation in degrees relative to the middle stimulus row, increasing
upward. The heatmap cells retain their original values. Fine-resolution moving
stimuli can have a horizontal axis in screen pixels.

**Normalize per unit** is on by default. Each unit uses its own RF color range
and waveform amplitude range, matching the main viewer; the numeric values and
physical units stay unchanged. Turn it off to compare exported units with
shared limits. The preview always uses the displayed unit's own scale, and
shared limits are calculated when exporting.

Use the preview's unit picker or arrows to inspect a unit without changing the
export selection. **All** and **Clear** change only the output selection.
Preview renders only the current unit and current page. Dragging and resizing
track cached plot pixels immediately; a fresh render follows on release.

Use **Layout → Save Layout…** (**⌘S**) to save a `.rfmlayout` file, and
**Layout → Load Layout…** (**⌘⇧L**) to restore it. Layouts include page names,
plot types, positions, sizes, normalization, output format, figure style, RF sum/subtraction
ranges, Timeline range and active bin, time-bin grouping, spatial grouping,
palette, smoothing, and HD display settings. Loading keeps the current source,
attached companions, and selected units. The source's time and spatial axes
must match the saved layout so a bin cannot silently refer to a different
time or position. An incompatible layout leaves the current layout intact.

Figure Studio freezes the current viewer settings and companion selection
when it opens. Return to the main window and reopen the composer to capture a
different state, or load saved layout settings. Indexed RF maps must finish
caching before multi-unit figure export is available. PDF creates a multi-page file; PNG and SVG create
page-based output directories with a manifest. SVG embeds a lossless PNG.

### Install utilities

Open **Utilities → Add-ons…** from Welcome or an open document. Python API 7
checks the official static host for `addons-api7.json`, then GitHub Releases
if the static index is unavailable. If GitHub is also unreachable it offers
the [static compatibility catalog](https://research.kaicao.me/static/rfmapping/addon_list.json). Choose **Sources → Add Source…** and paste the URL
of a catalog JSON file to browse another publisher's add-ons. The viewer saves
valid sources in your profile. Use **Sources** to switch catalogs and **Check
for updates** to refresh the selected one. **Remove This Source** removes the
subscription. Its installed packages remain available under **Installed add-ons**.
On macOS, choose **Get** or **Update** beside a utility.
Use its **More options → Remove…** menu to uninstall it. On Windows, select
the utility and choose **Uninstall**. Open RF maps pick up the change immediately.
If a tool window stays open, you can finish your work and close it. Installed
tools also work offline. Choose **Sources → Add-on Developer Guide** for a
working starter package and instructions for building, testing and publishing
your own catalog. See the [add-on API and catalog format](../contracts/python-addons.md).

**Detect RF** analyzes the selected unit and the RF plot's time window.
Choose **Whole-map baseline**, **Bottom two rows**, or **2D Gaussian**, select
a polarity, then click **Detect**. Both baselines use presentation-normalized
Hz and a signed SD threshold. The bottom rows follow the file's native order.
**Smooth once** applies the analysis package's exposure-weighted spatial
smoothing before thresholding.

The Gaussian fits one axis-aligned field directly to spike counts, with
presentation count × window duration as exposure. The default acceptance
threshold is ΔBIC ≥ 10 against a constant rate. Its outline covers observed
bins within half maximum. All three methods can return an empty mask.
**Overlay** draws the current result on the RF map. After running multiple
methods, **Highlight overlap** marks bins shared by all of them in purple.
**Save As…** writes the selected method's mask, center and settings to an
independent `.npz`. Use **Open Result…** for the same unit and time window.
Source installs of this add-on use Python 3.12+ and `pip install '.[detect-rf]'`
from the `python/` directory.

**File Labels** displays labels below the RF plot. Open **Utilities → File
Labels…** to add or remove custom labels, one per line. Every open view of
the same file reloads when you save. The viewer warns before downloading the
add-on for installation or update. File Labels repeats the recovery
warning when you click **Save**. Back up the RF file before saving labels.
The editor writes labels directly into the file, so copies and renamed files
carry them. Uninstalling File Labels leaves those edits in place. Without a
backup, rerun the original analysis to generate a fresh RF file. Both JSON and
indexed RF files can be opened by viewers without this add-on. Older profile labels
are available to save into the original file. The add-on also shows known probe and shank
identifiers from the RF metadata, file path, or loaded probe and waveform
companions. With channel geometry, the shank list covers the probe's
recorded channels.

**Generate probe and waveforms** takes a Kilosort folder. Choose a probe,
an output folder (normally the session's `data` directory) and one or both outputs.

- **Probe positions** writes `spike_position/ProbeA/positions.probe` (or
  `ProbeB`) and channel geometry. Positions use the median x/y of spikes
  on the unit's most frequent shank in the chosen sorting. A session-specific
  sorting produces session-local positions. Use the concatenated sorting
  for positions across sessions. The default selection uses curated
  good units. Choose all units to include unlabeled clusters.
- **Waveforms** reads the corresponding interleaved little-endian int16 AP
  recording. Enter its actual sampling rate, channel count including sync
  channels, and µV per count. The generator uses the Kilosort channel map
  and spike samples to average up to 500 complete snippets per unit,
  spanning 0.5 ms before to 1.5 ms after each spike. It writes a schema-v4
  companion in `waveform/ProbeA` or `waveform/ProbeB`. Existing output
  directories are protected. Reload the RF document after generation.

### Autocorrelogram (ACG)

Open **Utilities → Autocorrelogram (ACG)…**. From Welcome, select two folders in order.

1. Select the **Open Ephys session** containing `Record Node …`. In a lab archive laid out as `YYMMDD_N/YYMMDD/Record Node …`, choose the inner `YYMMDD` folder.
2. Select the **Kilosort output** for that recording and probe. Choose the folder containing `spike_times.npy` and `spike_clusters.npy`. It can be stored separately from the Open Ephys session.

The unit picker lists cluster IDs from the selected Kilosort output. Press **←** for the previous unit or **→** for the next. When opened from an RF map, ACG uses the map’s recording and sorting folders when it can identify the pair. The plot follows the RF map’s selection, and the arrow keys also change the unit in the map.

The default view uses 1 ms bins over ±50 ms. Each bar shows the number of
other spikes at that lag divided by the number of reference spikes and the bin
width in seconds (Hz). A spike’s pairing with itself is excluded. Distinct
spikes that fall in the zero-lag bin still count. Adjust **Bin (ms)** or
**Window ± (ms)** to change the plot. **Save…** exports it as PNG, PDF, or SVG.

### Cross-correlogram utility

Install **Cross-correlogram** from **Add-ons…**, then open it from **Utilities** to compare
two or three units from one session and probe. Choose the session folder, the
probe, and the units; two units produce one pair and three units produce all
three pairwise plots. The default bin width is 1 ms and the default window is
±50 ms. Positive lag means the second unit fires after the first. The vertical
axis is conditional firing rate in Hz. Save the figure from the utility when
the comparison is ready.

The utility uses spike times in seconds from data/probeA/adc_spike_time.npy
or data/probeB/adc_spike_time.npy, matched to the selected session's
kilosort/ProbeA/kilosort_N/spike_clusters.npy or ProbeB equivalent. It is
separate from the RF map plots and does not change the selected unit or RF
document.

### Keyboard shortcuts

Open **Help → Keyboard Shortcuts** for the in-app list. Use **Ctrl** in place
of **⌘** on Windows. NumLock and ScrollLock do not disable viewer shortcuts.

| Shortcut | Action |
| --- | --- |
| ← / → or [ / ] | Previous / next available unit |
| ↑ / ↓ | Previous / next timeline bin |
| Shift+, / Shift+. | Coarser / finer target time width |
| 1 / 2 / 3 / 4 | Switch between visible plot tabs in order |
| ⌘1–8 / ⌘9 (or Ctrl) | Select a document tab by position / select the last tab |
| Ctrl+Tab / Ctrl+Shift+Tab | Next / previous document tab |
| Shift+1 / Shift+2 | Toggle excitatory 1D / 2D overlay |
| Shift+0 | Show / hide RF overlays while keeping selected layers |
| F | Invert Y |
| P / Shift+P | Toggle Polar layout / cycle palette |
| - | Toggle RF Sum / A − B |
| D | Show or hide Display Options |
| ⌘⇧. | Show or hide units filtered by RF bins |
| ⌘O | Open an RF map |
| ⌘T | Open an RF map in a new tab |
| ⌘E | Open Figure Composer |
| ⇧⌘E | Export displayed data as CSV |
| Esc | Close waveform zoom, clear Probe region, or restore the full Timeline range |

### When something is unavailable

- **No units pass the filter:** widen the RF window, raise the zero-bin
  threshold, or turn off **Hide units with zero-spike RF bins**.
- **A companion panel is empty:** attach a matching file and check that it
  includes the selected cluster and probe.
- **A unit is missing after pairing:** that cluster ID is not usable in this
  RF file or is hidden by its filter. Select another unit or adjust the
  filter in that window.
- **Figure export is not ready:** wait for indexed-unit caching to finish and
  confirm that at least one unit passes the active filters.
- **A cell is gray in A − B:** check whether both windows have valid estimates
  for that location. In Hz mode the cell needs positive response exposure.

---

## Python 1.11.19 for macOS and Windows

Figure Studio offers Detailed and Slides / poster output. Slides / poster keeps
scientific axes, units and color scales while omitting acquisition and processing
details. Export uses the current probe region and unit filters and records the
companion files used to render the plots.

RF polar plots and click selection use calibrated azimuth bins. The Inspector
reports the displayed smoothed values. RF matrix export protects open recording
inputs, and saved RF overlays check their recording and probe identity. The ROI
annotation add-on supports selecting a unit by ID and prompts before closing
with unsaved changes. The macOS build is 111019 and the Windows build is 11120.

## Stable viewer 1.11.18: saved-result coordinate matching

Saved RF detections now check their recorded coordinates against the open RF
document. A shifted or reversed grid with the same dimensions is reported as
incompatible instead of placing masks and centers on incorrect locations.
Legacy results without coordinate metadata remain supported. macOS build: 111018.

## Stable viewer 1.11.17: macOS source synchronization

The macOS app includes the current Linux-validated viewer source: kind-directory
RF results, configurable result paths, shared Inspector baseline statistics,
numerical thresholds in Hz, and companion loading progress. Analysis summaries
can use distinct 1D/2D drop-bin settings. The update preserves the existing
macOS shortcuts, waveform zoom, ADN utility, and document reload behavior.
macOS Apple Silicon build: 111017.

## Stable viewer 1.11.16: shared result statistics and loading progress

**Inspector → Saved results** groups results by dimension and exact analysis
window. Excitatory and inhibitory thresholds and result status remain separate.
Mean/SD appear once only when their origin, baseline provenance, and numerical
values match. Different baselines remain explicitly labeled.

Per-unit saved baseline mean/SD are read directly using their recorded unit IDs.
Saved Smoothing 1 values remain separate from computed native RF statistics.
Each threshold shows its signed SD formula and the corresponding Hz cutoff
from that baseline. Invalid saved values remain unavailable; the viewer does
not rerun detection or substitute unsmoothed values for a saved baseline.

Loading progress identifies tuning curves, probe geometry, and waveform work.
Reload also identifies saved-result loading while retaining the RF unit count.
The progress indicator remains active through companion loading so RF unit
loading alone is not presented as completion of the whole document.

The release includes macOS Apple Silicon build 111016 and Windows x64 build
11117 from the same viewer source. RF analysis and source data are unchanged.

## Stable viewer 1.11.14: concise Inspector results

Inspector stays above its owning viewer so clicking or navigating the RF map
does not hide it. Result summaries put saved threshold multipliers, computed
mean/SD in Hz, detection status, and the saved analysis window together.
Detailed paths, algorithm parameters, and provenance remain available separately.

Mean/SD retain their current-source interpretation and calculation. Original
detector statistics are not reconstructed. The release includes macOS Apple
Silicon build 111014 and Windows x64 build 11115 from the same viewer source.

## Stable viewer 1.11.13: Inspector result statistics

**View → Inspector… → Saved results** shows the saved SD threshold multiplier
and **computed current-source mean-rate statistics**, separately for 1D and 2D
results. The computed mean and standard deviation use the saved analysis time
window and recorded spatial reference.

Original detector numerical statistics and temporal aggregation were not saved.
The computed values therefore describe the current RF source; they are not a
reconstruction of the original detector's mean/SD. Missing or unsupported
window/reference provenance is shown as unavailable instead of substituting
current display settings. The viewer does not rerun RF detection or change
source data.

The release includes macOS Apple Silicon build 111013 and Windows x64 build
11114 from the same viewer source.

## Stable viewer 1.11.12: configurable RF result paths

**Settings → Paths** controls the regex used to recognize RF documents stored
in a kind directory and select their saved result filenames. The editor
validates regex syntax, restores the default rule, and previews the paths for
the current RF document. RF Results, saved overlays, and reload use the same
configuration. RF source data and saved analysis files remain read-only.

The regex matches the complete immediate parent-folder/file-stem pair, such as
`regular/regular_261019_1`, without the extension. Use `/` on both platforms.
Matched `.rfmap` and `.json` documents read `rf_2d_ext.npz`, `rf_1d_ext.npz`,
`rf_2d_inh.npz`, and `rf_1d_inh.npz` from the source directory; optional analysis
summaries are `analysis_ext.json` and `analysis_inh.json`. Documents that do not
match retain source-named results. A missing result never selects a different
layout. An empty or invalid regex cannot be saved.

The release includes macOS Apple Silicon build 111012 and Windows x64 build
11113 from the same viewer source.

## Stable viewer 1.11.10: Windows build 11112

Windows uses the same 1.11.10 application version as macOS. Build 11112 retains
all four fixes from the superseded Windows 1.11.11 package: Figure Studio
previews, binary input hashing, Windows Arial fonts, and CSV Save dialog focus.
The build number appears in Windows download filenames so earlier artifacts
and their checksums remain available unchanged.

## Superseded Windows viewer 1.11.11

Windows build 11111 fixes a blank Figure Studio preview caused by themed
preview frames covering their plots. Added panels render on the composition
canvas, including HD tuning curves. Export manifests hash the original input
bytes in binary mode on Windows, and image exports resolve the installed
Arial fonts for readable labels. CSV Save dialogs stay attached to the
active document window.

## Stable viewer 1.11.10

Version 1.11.10 is also available on Windows x64 (build 11110), with the same
ADN annotation, overlay, Inspector, and reload features. Use Ctrl+R on Windows.

Version 1.11.10 remembers live overlay selections, reloads with ⌘R while keeping
existing plots visible, and loads indexed RF units outward from the current
unit. The waveform panel has a single-line header and a taller plot. Native
macOS full screen can expand beyond the display size recorded at launch.

## Stable viewer 1.11.9

Version 1.11.9 restores plot keyboard focus after closing Annotate ADN, so
Left and Right immediately resume unit navigation.

## Stable viewer 1.11.8

Version 1.11.8 repaints the covered plots when leaving waveform zoom on macOS,
so one Escape restores the main view without enlarged waveform remnants.

## Stable viewer 1.11.7

Version 1.11.7 moves ADN annotation to Utilities, adds HD-class colors and
filters to its probe view, and keeps the sidebar available for waveform.
The RF overlap master switch hides and restores the selected layers without
changing their checks.

Version 1.11.6 adds the probe unit-info hover preference.

## Stable viewer 1.11.5

Version 1.11.5 adds independent excitatory/inhibitory 2D/1D overlay checks,
saves the selected layers, and reads multiple RF component centers per unit.

## Stable viewer 1.11.4

Version 1.11.4 adds **Annotate ADN…**: circle probe units, use Undo/Clear, and
save per-probe IDs to `session/data/adn_neuron.npy`. **Only ADN** filters the
viewer and figure exports. Hover over a probe unit to see its ID and physical
x/y coordinates.

Version 1.11.3 adds **RF overlap** to the foldable Display options. Choose
None, 2D, 1D, or Both, or press **Shift+1 / Shift+2 / Shift+0** for 1D / 2D /
None. The shortcuts also work while Display is folded and preserve text editing.

Version 1.11.2 restores native macOS welcome-window controls and trackpad
scrolling in Settings and Timeline. Settings can overlay saved 2D, 1D, or both
RF results using configurable bin borders and separate intersection colors.
RF and RF Results keep the same plot geometry when switching tabs.
Unit and response details are available from View → Inspector; unavailable
probe, waveform, and tuning-curve panels start folded.

Version 1.11.1 corrects RF Hz using saved presentation counts and the response
window duration, adds the saved RF Results tab and tab visibility preferences,
and retires the separate Free-Moving alpha application.
The Windows 1.11.1 packaging target brings these changes and the Figure Studio
features below to Windows x64, using the same Python viewer source.

Version 1.11.0 introduces movable, resizable figure widgets with preset frames,
saved layouts that retain their rendering settings,
per-unit normalization, and a current-unit preview independent of the output
selection. On macOS, Close All Windows keeps the application running; reopening
it from the Dock restores the welcome window when no other windows remain.

HD tuning and RF azimuth both increase clockwise: RF −90° aligns with HD 270°,
RF 90° with HD 90°, and 0° with 0°. Line plots wrap around zero without
mirroring the rates; polar curves and labels use the same direction on screen
and in figure exports. HD plots use opaque white backgrounds. TC data is unchanged.

Version 1.10.3 added probe-panel drag selection with a live rectangle. A click selects
the nearest visible unit and clears any region filter.

Open **RF Map Viewer → Utilities → Cross-correlogram…** on macOS to compare
two or three units independently of the RF plots. Choose a session folder,
probe, and units; three units produce the three pairwise plots. The default is
1 ms bins and a ±50 ms window. Positive lag means the second unit fires after
the first, and the y-axis is conditional firing rate in Hz. The utility reads
`data/probeA/adc_spike_time.npy` (seconds) and the matching session's
`kilosort/ProbeA/kilosort_N/spike_clusters.npy`, or the corresponding ProbeB
files, using Pynapple. Figures can be saved with an opaque white background.

Version 1.10.2 opens JSON and indexed RF files when the descriptive
`spikeCountDefinition`, `occupancyTimeDefinition`, or `occupancyTimeSecSize`
fields are absent. It still rejects explicit conflicting definitions and sizes,
normalized responses, invalid raw counts, and inconsistent occupancy. This
corrects compatibility with existing files without changing their data.

Version 1.10.1 restores macOS keyboard navigation, gives newly opened documents
focus on their visible plot, and returns keyboard focus to clicked viewer
controls after editing a field. Caps Lock preserves F/D/P actions; Shift+P
selects palette cycling. Native arrow-key keypad/Fn flags do not suppress
navigation. Colored RF exports retain the live view's zero-based color scale;
nonuniform time bins can be grouped across the full physical duration.
Missing-occupancy cells stay missing during temporal smoothing; sampled zero
responses still contribute normally. Raw-count schema markers are validated,
and large integral IDs and count sums retain their precision. Unit-picker
refreshes reuse visibility results; probe filtering, paired selections after
background loading, and Auto tuning orientation remain synchronized.

Version 1.10.0 adds indexed RF input and progressive caching.

Version 1.9.9 separates data, display calculations, settings, and figure
composition into focused modules. Stable regression tests share synthetic
fixtures and run once through the same command in remote validation and
macOS PR checks.

Version 1.9.8 shares Delay/RGB calculations between the viewer and Figure
Composer, preserving the first equal peak after smoothing and distinguishing
black zero-response cells from gray, marked cells with no occupancy. Temporal
results use a bounded cache, spatial display controls avoid redrawing companion
panels, and waveform navigation keeps one active read plus the latest pending
unit. The stable macOS package does not require HDF5.

The stable viewer accepts legacy JSON `.rfmap`/`.json` files and version-2
indexed NPZ `.rfmap` files. It detects the file signature rather than requiring
a `.npz` extension. The indexed reader decodes shared metadata and the first
unit, displays the plot, then caches the rest off the Tk thread. A small
bottom-right progress bar reports cached units. Selecting an uncached unit
prioritizes it; repeated visits reuse immutable arrays. Multi-unit Figure
Composer is available after the cache completes. Errors preserve loaded units
and expose Retry; closing or replacing a document cancels pending reads.

Legacy JSON still loads the complete document. Indexed archives store UTF-8
JSON in a `uint8` `metadata` entry, plus `unitPool`, `xPositions`, `yPositions`,
`timeBinEdges`, `occupancyTimeSec`, and one `unit_<ID>` array per recorded ID.
Each unit has axes `(y, x, time)`, including singleton dimensions. The reader
requires `formatVersion=2`; no transpose, time-axis trimming, or rate conversion
is applied while reading. See the shared file contract for details.

JSON documents and indexed archives may omit `spikeCountDefinition`,
`occupancyTimeDefinition`, and `occupancyTimeSecSize`. Occupancy is validated
against the spatial axes in `unitsSpikeCountsSize`, including MATLAB's
singleton-axis JSON encoding. Explicit definitions and sizes must still match
the raw-count contract. Both formats require `responseUnits=spike_count` and
`responseNormalization=none`, valid occupancy, and non-negative integer counts.

Counts are raw non-negative integers. Occupancy dimensions come from the
y-by-x axes in `unitsSpikeCountsSize`. Each qualifying trial contributes once
per final spatial bin, and occupancy sums the qualifying trial durations.
At least one spatial cell must have positive occupancy.

The default RF value is mean firing rate in Hz: counts in the selected response
window are divided by presentations times the window duration in seconds.
Spatial rebinning and smoothing pool counts and presentation-based exposure
independently before division. Legacy files without presentation counts are
viewable in count mode. Raw spike
count remains available as the other value mode. MATLAB `jsonencode` numeric
scalars are restored for singleton `unitPool`, `xPositions`, `yPositions`, and
`occupancyTimeSec` dimensions. A singleton-y RF map keeps the `30:7` Cartesian
footprint and seven-unit Polar ring across live plots, timeline thumbnails, hit
testing, and figure exports.

The RF tab can show a compact **Local Average Waveform** panel in the left
sidebar. Double-clicking the waveform opens a large, in-window view; another
double-click, **Esc**, or **Done** restores the compact panel. Unit information
and response timing are available in **View → Inspector…**. The probe/waveform
sidebar and HD pane start folded when their companion data are absent; attaching
data expands the corresponding pane. A manually folded pane stays folded. The
viewer auto-discovers the read-only schema-v4 SpikeInterface
artifact at `data/waveform/ProbeA` or `ProbeB` and shows the selected unit's
baseline-corrected average template on the best-PTP channel plus the four
nearest channels. **Settings → Waveform** controls whether the panel is shown
and switches between `Same x column` and `Same shank`; both modes intentionally
match the notebook's nearest-four selector rather than forcing two channels
above and two below. Figure Composer exports the same payload with a shared
symmetric µV scale across selected units and records the manifest, metadata
tables, and selected template files in provenance.

**Settings → Tuning Curve → Tuning Curve Session** selects the positive
same-date session number used for automatic tuning-curve discovery. For an RF
file below `260730_3`, for example, a value of `2` reads only from
`260730_2/data/tuning_curves/ProbeA` or `ProbeB`; it does not fall back to a
different session. The default is session `1`.

Press **P** to switch the RF display between Rectangle and Polar layouts.
Press **Shift+P** to cycle the color palette.
These also work while the closed, read-only unit or value-mode picker has
focus. Editable fields and open pickers keep their normal key handling.

With a plot, plot tab, or toolbar button focused, **← / →** selects the
previous / next unit, **↑ / ↓** selects the timeline bin, and **1–3** switches
plot tabs. **Shift+,** makes the time resolution coarser and **Shift+.** makes
it finer, one source bin at a time, matching the Navigate menu. Input fields
keep their normal editing keys; Command, Control, and Option combinations do
not trigger the plain-key viewer actions.

Press **-** (or **View → Subtract RF Windows (A − B)**) to toggle between
the usual RF window sum and the difference of two independently adjustable
windows. In difference mode the RF controls read
**(start ms – end ms) − (start ms – end ms)**. For example, set A to
**80–160 ms** and B to **0–80 ms** (the initial difference defaults).
**Settings → RF Map → Timing** saves the default mode, the Sum window, and
both A − B windows. Switching modes restores that mode's last used range;
new windows start with the saved defaults, and **Reset** restores the active
mode's defaults. All windows snap to source-bin edges and exclude their end
edge. Each window uses the selected metric and spatial pooling/smoothing
before subtraction. In Hz mode the viewer divides each window's counts by
its own response exposure, then subtracts the two rates. Negative differences
are blue, zero is white, and positive differences are red. The displayed-data
CSV and Figure Composer include the signed result and both windows.
Documents in a sync group also synchronize the subtraction mode and both RF windows. The
zero-spike unit filter continues to use window A. RF windows do not restrict
the timeline or alter Delay / RGB.

Press **D** to show or hide **Display Options**; the expanded button reads
**Hide (D)**. These shortcuts leave text entry, including negative time
values, available while an input has focus.

**Display → RF overlap** has independent checkboxes for excitatory and inhibitory
**2D** and **1D** saved outlines. **Shift+1** and **Shift+2** toggle the excitatory
**1D** and **2D** layers. The **RF overlap** master checkbox or **Shift+0** shows or
hides all selected layers without changing their checkboxes, even while Display is folded. These
controls apply to the current window; save defaults in **Settings → RF Map**.

Press **Command+Shift+.** (or use **View → Show Filtered Units / Hide Units
with Zero RF Bins**) to toggle the Settings zero-bin unit filter. It restores
or hides the affected units while preserving the current time windows,
palette, and other display controls. The filter preference is saved and
updated in open viewer and Settings windows. **Shift+.** alone still adjusts
the target time width.

Run it from source with:

```sh
~/.virtualenvs/rfmapping/bin/python rfmapping_gui.py /path/to/result.rfmap
```

Opening the app without a path shows Welcome with an **Open…** button and recent RF maps. Release packages
do not contain or auto-load sample RF data.

Its macOS identity is `RF Map Viewer.app`, bundle ID
`org.local.rfmapping.viewer`, and version/build `1.12.10` / `112010`. Build it with:

```sh
script/build_python_stable_macos_app.sh
```

The packaged macOS and Windows viewers enable **Auto Update** by default.
Use **Settings → General** to turn it off or check manually. Background checks
run at startup at most once a day. A downloaded update installs on quit or
immediately with **Update Now**. **Skip This Version** suppresses that release.
Windows Setup uses the normal Windows elevation prompt. Users of previous
portable versions can move to 1.12.10 by running the installer. Both builders require Go 1.25 or later.

The Windows x64 release is a single Inno Setup installer (version 1.12.10,
build 11210). Run the following script on a Windows build host with Python 3.14,
PyInstaller, and Inno Setup 6 to build and test it.

```powershell
script/build_python_stable_windows_app.ps1
```

The script writes `RF_Map_Viewer-python-1.12.10-full-windows-x64-build11210-setup.exe`
under `dist/windows/`. GitHub displays the SHA-256 digest alongside the installer.

Setup registers RF Map Viewer in File Explorer’s **Open with** menu for RF
`.rfmap` and `.json` files. Use **Ctrl+Shift+W** to close all viewer windows.

The builder verifies the staged application and a silent temporary installation with the RF
fixture, TkDND, and packaged PDF/PNG/CSV export smoke tests. Both macOS and
Windows builders also run `--self-test-isolated` to exercise the spawned
document loader inside the packaged executable.

The release workflow also accepts `python-stable-windows` to build only a
Windows candidate without publishing. See [release instructions](../release/README.md)
for adding Windows packages to an existing Python release.

Windows and macOS use the same Python viewer source, including cancellable
large-file loading, compact count storage, cached time-window calculations,
and filename-based window titles.

### Stable development and validation

The Tk window and CLI entry point remain in `rfmapping_gui.py`. Supporting
code lives in `rfmapping_viewer/`:

| Module | Responsibility |
| --- | --- |
| `rf_model.py`, `companions.py` | Read-only data adapters and cached display values |
| `adn_selection.py`, `adn_annotation_window.py` | Physical-coordinate selection and NPY storage, separate from the annotation UI |
| `display.py` | Numeric response projection, spatial grouping and color scales |
| `plot_viewmodel.py` | Display matrices, timeline frames, selections and cell readouts |
| `spatial_canvas.py`, `timeline_canvas.py`, `probe_canvas.py`, `tuning_canvas.py`, `waveform_canvas.py` | Plot rendering and hit testing |
| `matrix_csv.py` | Displayed matrix rows, including source-bin and response-window coordinates |
| `settings.py`, `settings_window.py` | Validated preferences and their Tk editor |
| `viewer_state.py` | Paired-window state and waveform worker results |
| `figure_models.py`, `figure_rendering/` | Validated figure plans and Pillow drawing by plot type |
| `figure_export.py` | Public export API, output formats, manifests and atomic publication |
| `figure_composer.py`, `export_inputs.py` | Frozen figure inputs, scientific data, input identity, and CSV publication |
| `addons/advanced_output/studio.py` | Installable Figure Studio page editor, preview and export workflow |
| `constants.py`, `paths.py`, `tk_support.py` | Stable identity, discovery, and native integration |

Data and display modules can be imported without Tk or HDF5.
Tests import each function from its owning module and share synthetic fixtures
in `tests/gui_test_support.py`.

Run the complete stable regression suite on the configured remote host:

```sh
ssh "$RFMAPPING_REMOTE_HOST" 'cd ~/Developer/rfmapping_gui/python && \
  RF_MAPPING_TEST_PYTHON="$HOME/.virtualenvs/rfmapping/bin/python" \
    xvfb-run -a script/test_python_stable.sh'
```

The remote virtual environment must include Tk; Xvfb supplies a display, not
the Tk runtime. A missing Tk runtime fails the suite. `pytest-stable.ini`
selects stable tests, including all window interactions. The macOS PR check
and stable release job use the same test script without Xvfb.

## Install and launch

Install the stable viewer on the configured execution host:

```sh
ssh "$RFMAPPING_REMOTE_HOST"
cd ~/Developer/rfmapping_gui/python
~/.virtualenvs/rfmapping/bin/pip install -e '.[test]'
~/.virtualenvs/rfmapping/bin/rfmapping-viewer /path/to/result.rfmap
```

The macOS app uses the stable release metadata and build script:

```sh
script/build_python_stable_macos_app.sh
script/install_python_macos_app.sh --preflight
```

`script/build_and_run.sh` also targets this stable application. The default
installer action remains a read-only preflight; installation requires
`--install`.

## Offline session/EBC report

`script/render_session_overlay.py` remains a standalone renderer for exported
session-overlay JSON. Its self-contained HTML report includes session playback,
world geometry, stimulus timing, EBC maps, spike timelines, and PNG snapshots.
It is separate from the retired Free-Moving HDF5 viewer.

```sh
~/.virtualenvs/rfmapping/bin/python script/render_session_overlay.py \
  /path/to/session-overlay.json /path/to/session-overlay.html
```
