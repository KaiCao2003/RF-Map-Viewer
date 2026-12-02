# Web Viewer 1.10.4

The current source ports the stable Python viewer's non-export updates:
saved Settings, welcome/recent-file actions, HD input compatibility and Class 3,
Probe selection, and companion synchronization between paired tabs. Figure
Studio/export updates and the separate Free-Moving alpha are excluded.

Open **Add-ons…** on the welcome screen or in a document to install optional
tools from the GitHub add-on catalog. **Check for updates** refreshes the catalog.
Each user chooses what to install and can open, update, or remove each tool there.

- **Cross-correlogram** loads sorted units from a server-side recording session
  and plots rates in Hz for pairs of two or three selected units. Each plot can
  be saved as an SVG.
- **Annotate ROI** opens the current RF map’s probe geometry. Load or create
  a named ROI, select units individually or by region, then save and download
  `<name>_unit.npy`. The viewer remembers the last saved ROI name.
- **Generate probe and waveforms** reads a Kilosort folder and optional calibrated
  raw AP recording, then provides a ZIP of the chosen probe and waveform files.

Open **Settings…** on the welcome screen or use the gear button in the viewer
(**Command/Ctrl+,**). Its General, RF Map, Waveform, and Tuning Curve sections
save defaults in this browser. General controls HD/Probe visibility and automatic
loading independently; manual attachment remains available when auto-load is off.
RF defaults adapt to each file's axes, while the Timeline keeps its full time
support. Saving applies to the current viewer and synchronizes runtime settings
with opted-in paired tabs. **Restore Defaults** takes effect when saved.
**Close map** returns to the welcome screen, whose Recent RF maps list can reopen
a file or be cleared without changing the files.

HD readers accept current columnar tuning JSON, nested schema-v2 JSON, and legacy
unit-ID-to-rate mappings. Saved classes 0–3 are accepted; Class 3 has a blue badge,
and its saved `kappa_cutoff` and class description are available under **Info**.
Saved classifications are displayed directly. Observation files pool counts and
occupancy; legacy rate-only files average finite rates and use missing-aware
Gaussian smoothing, without inventing counts or exposure.

The Web implementation contains a FastAPI backend in `backend/` and a
React/Vite frontend in `frontend/`. The backend owns its figure renderer and
does not import the analysis repository or the Python/Tk implementation.
Version 1.10.3 routes viewer keyboard commands consistently with Command or Ctrl.
Use the arrow keys to navigate units and timeline bins, 1–3 to switch views,
and ? for the shortcut list. Editing a field or using a native select preserves
its keyboard behavior. Escape dismisses the active dialog before acting on the
document. Figure Composer and displayed-data export remain on Command/Ctrl+E
and Command/Ctrl+Shift+E respectively.

Version 1.10.2 aligns HD tuning curves with clockwise-increasing RF azimuths
in both the viewer and figure exports: RF −90° matches HD 270°, RF 90° matches
HD 90°, and 0° matches 0°. Line plots remain centered on zero, and polar
curves and angle labels use the same clockwise convention.

Version 1.10.1 opens current MATLAB JSON and indexed exports that omit
`spikeCountDefinition`, `occupancyTimeDefinition`, and `occupancyTimeSecSize`.
Explicit conflicting definitions remain invalid, and actual raw counts and
occupancy are still validated against the declared axes.

Version 1.10.0 adds version-2 indexed NPZ `.rfmap` input and a progressive
unit cache. The first unit opens immediately; one background reader caches the
remaining units, prioritizing the latest selected unit. The bottom-right status
shows progress and Retry on an error. Loaded units remain available after a
failure, and closing or replacing a document cancels pending reads. Figure
Composer becomes available when all units are cached. Legacy JSON retains its
whole-document loading path.

**Pair Windows** links opted-in viewer tabs on the same origin. Unit navigation
uses the union of their quality-visible recorded IDs; a unit absent or filtered
in one dataset displays an explicit N/A there. Display settings, selected
cells, timeline selection, and RF Sum/A − B windows synchronize without
changing either input file.

Press `-` or select **RF A − B** to subtract two half-open, edge-snapped RF
windows. Each window applies the selected count/rate metric and spatial
pooling/smoothing before subtraction. Negative results are unavailable gray
cells; zero remains zero. Defaults are A = 80–160 ms and B = 0–80 ms. Switching
modes preserves each mode's last range. **Save timing defaults** persists the
mode and all windows for new datasets, and **Reset windows** restores the
saved defaults for the active mode. The CSV and Figure Composer include both
windows; the native zero-bin filter continues to use A. Delay/RGB and timelines
retain the full source time axis.

Press `D` to show/hide Display Options and `Command/Ctrl+Shift+.` to show/hide
filtered units. `Shift+,` makes time resolution coarser and `Shift+.` finer by
one source bin. Plain viewer keys preserve editable fields and modifier chords.
Waveform navigation keeps one active read plus the latest pending unit. Live
and exported RGB plots share full-time delay bounds, preserve the first equal
peak, show zero response in black, and mark unavailable occupancy in gray.

The viewer retains the occupancy-aware RF contract. Mean firing rate is
the default display and export value: selected raw counts are divided by
`occupancyTimeSec` in seconds. Count remains available. Spatial reduction and
smoothing combine count and occupancy separately before dividing, and the
default strongest cell is selected by firing rate rather than raw count.

The viewer also discovers the read-only schema-v4 waveform artifact for the
current probe, renders the selected unit's local average in the main workspace,
and exports it from Figure Composer with a symmetric microvolt scale shared by
the selected units. The channel selector matches Python's Same x column and
Same shank modes. Automatic HD discovery uses one exact positive session
(default `1`) without falling back to a different session. Press `P` to toggle
rectangular/polar spatial views and `Shift-P` to cycle the palette.

The Web viewer applies the Python responsiveness updates to its own backend
and frontend. RF counts are cached as the smallest unsigned integer type that
preserves the source values; existing float64 caches rebuild on the next open,
and HTTP responses keep their float64 format. Replacing or cancelling a file
selection discards its pending response, unit navigation keeps a bounded
response cache, and canvas draws coalesce to the latest state once per frame.
Hidden RF plots skip rendering, and repeated plot and timeline calculations
reuse prepared values. Plot range affects the 2-D RF view only; timelines keep
their full time axis.

The native zero-spike unit filter is enabled by default at a threshold of one
bin. It evaluates the current 2-D RF sum window on the source `y × x` grid
before display rebinning or smoothing; the timeline keeps its independent full
time axis. Unit navigation, Probe selection, Figure Composer, and export all
use the same quality-visible unit set.

Figure Composer freezes its source/filter/companion snapshot. RF
Cartesian/Polar plots share scalar bounds across the selected units, waveform
plots share symmetric bounds per channel mode, and preview/final rendering use
the same recipe. PDF output embeds a lossless RGB raster and manifest metadata;
PNG and SVG directories include per-page integrity plus `manifest.json`, with
SVG explicitly recording its lossless embedded-PNG rendering contract.

## Input files

The viewer opens current RF JSON and version-2 indexed NPZ archives saved as
`.rfmap` or `.json`, detecting the ZIP signature rather than the extension.
Indexed archives contain a UTF-8 uint8 `metadata` entry, shared numeric axes
and occupancy, and exact `(y, x, time)` `unit_<ID>` arrays. The filename
extension does not change the RF schema. HD tuning-curve JSON can be attached as `.tc` or as
the legacy `tuning_curves.json`; automatic discovery prefers
`tuning_curves.tc`. Spike-position CSV can be attached as `.probe` or as the
legacy `positions.csv`; automatic discovery prefers `positions.probe`.
RF maps are primary documents; use the HD and Probe companion choosers after an
RF map is open.
RF JSON payloads must include raw finite non-negative integer `unitsSpikeCounts`,
`responseUnits=spike_count`, `responseNormalization=none`, and a finite
non-negative `occupancyTimeSec` matrix matching the declared spatial axes.
The descriptive fields `spikeCountDefinition`, `occupancyTimeDefinition`, and
`occupancyTimeSecSize` are optional in both formats; any explicit values must
match the raw-count contract. A
zero-occupancy cell must contain only zero counts, and at least one cell must
have positive occupancy. Payloads from earlier
versions that omit the occupancy contract or contain normalized response
values are intentionally rejected. MATLAB singleton encodings are accepted
for 1-by-1, 1-by-N, and N-by-1 occupancy matrices when the declared sizes make
the shape unambiguous. Input files remain read-only.

## Install, test, and run

```sh
cd ~/Developer/rfmapping_gui/web
~/.virtualenvs/rfmapping/bin/pip install -e '.[test]'
PYTHONDONTWRITEBYTECODE=1 ~/.virtualenvs/rfmapping/bin/python -m pytest -q

cd frontend
npm ci --no-audit --no-fund
npm test
npm run build

cd ..
MOUSELINE_LOGIN_ANSWER='local-development-only' \
MOUSELINE_AUTH_GENERATION='local-development-v1' \
RFMAPPING_GATE_DB='/tmp/rfmapping-local-development.sqlite3' \
PYTHONPATH=backend ~/.virtualenvs/rfmapping/bin/python -m rfmapping_web
```

The source layout serves `frontend/dist`; immutable production releases retain
the existing deployed `rfmapping_web/` plus `web/dist` layout.
The three inline authentication settings above are disposable development
values. Production reads its mode-600 access-gate environment file as described
in the deployment guide.

After the backend and frontend tests pass and `frontend/dist` has been built,
create the versioned GitHub Release payload with:

```sh
deploy/build_release_archive.sh
```

## Deployment

Deployment scripts remain scoped to the existing production identity and
storage root. From `~/Developer/rfmapping_gui/web`, follow
[`deploy/README.md`](deploy/README.md). A normal release is staged first;
activation is an explicit separate action.

To verify keyboard behavior in Chromium, build the frontend, activate the Web
backend environment, then run `npx playwright-core install chromium` and
`npm run test:keyboard` in `web/frontend`. The check starts a loopback server
and opens a temporary two-unit RF file. In a full repository checkout,
`npm run test:utilities` exercises all three tools in Chromium using synthetic
recording inputs and archives built from the official add-on sources.
