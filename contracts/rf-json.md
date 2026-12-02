# RF Mapping File Contract

All three stable viewers consume the RF JSON document below.
Python, Swift, and Web stable 1.10.0 additionally accept the version-2 indexed archive.
The preferred extension is `.rfmap`; `.json` is also accepted because
`RFmapping_core.m` can write the same current payload under either filename.
The extension does not change the schema.

Required top-level fields:

- `unitsSpikeCounts`: finite, non-negative integer spike counts with axes
  `(unit, y, x, time)`.
- `unitsSpikeCountsSize`: four positive integers matching that exact shape.
- `unitPool`: one unique integer recorded unit ID per first-axis entry.
- `xPositions` and `yPositions`: finite coordinates matching the spatial axes.
- `timeBinEdges`: finite seconds, strictly increasing, with `time + 1` values.
- `responseUnits`: exactly `spike_count`.
- `responseNormalization`: exactly `none`.
- `occupancyTimeSec`: finite, non-negative seconds with axes `(y, x)`.

Python and Swift 1.10.2 and Web 1.10.1 accept JSON and indexed exports that omit
the following descriptive fields. When present, they must match these values:

- `spikeCountDefinition`:
  `each_qualifying_trial_contributes_once_per_final_spatial_bin`.
- `occupancyTimeSecSize`: two positive integers matching the y-by-x axes in
  `unitsSpikeCountsSize`.
- `occupancyTimeDefinition`:
  `sum_of_qualifying_trial_durations_per_final_spatial_bin`.

Omitting these fields does not change count or occupancy semantics. Viewers
validate the occupancy values and dimensions against the declared count axes,
restoring MATLAB's scalar/vector encoding for singleton JSON dimensions.

At least one spatial cell must have positive occupancy. A cell with zero
occupancy must have zero spike counts for every unit and time bin. Unknown
top-level fields are metadata and do not invalidate an otherwise valid
document. Geometry-specific fields written for vertical bars remain metadata
in the shared base contract.

The optional `rfmapFileLabels` field stores custom file labels as a JSON array
of strings. In JSON RF files it is a top-level property. In indexed RF files
it belongs in the UTF-8 JSON object in the `metadata` array. Readers that accept unknown metadata can ignore this field. An empty array records that custom
labels were cleared. Automatic probe and shank labels are display metadata.

The Python viewer uses `stimulusPresentationCounts`, a non-negative integer
matrix with axes `(y, x)`, for firing rate. For a selected half-open lag window,
Hz is the summed raw spike count divided by the presentation count times the
window duration in seconds. Combining time bins uses their actual edge widths,
including nonuniform bins. `occupancyTimeSec` describes stimulus display time;
it is not the denominator for an arbitrary response lag window.

Python combines or smooths counts and presentation-based exposure separately
before division. A zero-occupancy or zero-presentation cell is unavailable in
rate mode. Legacy files without `stimulusPresentationCounts` remain viewable
as counts; Python does not infer presentation counts from occupancy. This rate
correction is specific to Python; Swift and Web need separate updates.

Version 1.9.5 intentionally does not support earlier RF payloads that omit this
occupancy-aware contract or store already-normalized values in
`unitsSpikeCounts`.

Unit array index and recorded unit ID are different namespaces. Time-window
sums use the half-open interval `[start, end)` and endpoints must correspond to
stored edges. Viewers convert seconds to milliseconds only for display.

Companion HD tuning JSON uses `tuning_curves.tc`, with `tuning_curves.json` as
a filename fallback. Spike-position CSV uses `positions.probe`, with
`positions.csv` as a filename fallback. Probe channels remain in
`channels.csv`. Session-relative companion discovery prefers the dedicated
extensions and HD tuning data is matched by recorded unit ID. RF maps are the
primary viewer documents; `.tc` and `.probe` are attached to an open RF map so
their recorded unit IDs have a dataset context. The Python File Labels editor
may replace the RF file on Save to update its custom labels. Scientific RF
values and companion files remain read-only.

## Indexed `.rfmap` version 2 (stable viewers 1.10.0)

The file is a compressed NPZ (ZIP of NPY entries), keeping the `.rfmap`
extension. Its ZIP directory indexes each `unit_<recorded ID>` entry; `unitPool`
preserves display order. Keys are accessed without the `.npy` suffix.

| Entry | Representation |
| --- | --- |
| `metadata` | One-dimensional `uint8` UTF-8 JSON; includes `formatVersion=2` and `unitsSpikeCountsSize` |
| `unitPool` | One-dimensional `int64` recorded unit IDs |
| `xPositions`, `yPositions` | One-dimensional spatial coordinates |
| `timeBinEdges` | One-dimensional bin edges in seconds |
| `occupancyTimeSec` | `(y, x)` occupancy seconds |
| `stimulusPresentationCounts` | `(y, x)` non-negative integer presentations; required for Python Hz display |
| `unit_<ID>` | `(y, x, time)` raw counts, written as lossless `float64` |

The declared overall shape still includes the unit axis, but there is no
`unitsSpikeCounts` entry. NPY preserves MATLAB's array order and singleton
dimensions; do not transpose or reshape unit arrays. Reading retains the full
time axis and the same presentation-based normalization and half-open window semantics
as JSON. Python validates each unit when loaded and caches a losslessly compact
unsigned-integer copy. The viewer never rewrites input files.
