# Component versioning and releases

Python is the feature reference for this repository. The supported stable
feature generation is `1.12.x`. Patch numbers identify coordinated or
target-specific releases within each generation. Each viewer documents its
supported input contracts.

The Free-Moving alpha application has been retired from the active source and
release workflow. Its historical Git tags and published artifacts are retained.
The Python package and generic launcher now identify the stable viewer.

Python 1.11.19 (macOS build 111019 and Windows build 11120) and
Swift 1.11.1 (build 111001) include automatic GitHub updates and an opt-in
utility catalog. Desktop builders require Go 1.25 or later. The independent
`addons-v*` tags publish a catalog and a separate archive for each utility.
Set each changed add-on's version and contributions in `addons/catalog.json`
before publishing a new catalog tag. The release contains the API 4/5 desktop
index (`addons-v3.json`), the API 2/3 index (`addons-v2.json`), and the
original utility index (`addons.json`). The add-on workflow copies compatible
archives from the published API 3 release and checks their SHA-256 digests.
For example, 1.11.23 can install Window Sync 1.0.0 from the same release that
offers Window Sync 1.1.0 to 1.12.x.
[Python add-on API and publishing](../contracts/python-addons.md).
Figure Studio adds compact slides and poster output, and
exports the current probe region and unit selection.

Python 1.11.18 rejects saved RF detections whose recorded coordinates differ
from the open RF document, including shifted or reversed grids with unchanged
dimensions. Legacy results without coordinate metadata remain supported.
The macOS Apple Silicon build is 111018.

Swift 1.11.0 aligns the core viewer with Python 1.11.18: presentation-based Hz,
saved results and statistics, full Reload, persistent overlay visibility, and
HD-class-aware ADN annotation. Its macOS build is 111000. CCG and the newer
Python Figure Studio/PDF features remain outside this update.

Python 1.11.1 corrects RF Hz to counts divided by saved
presentation counts and response-window seconds, adds the saved RF Results
tab, and lets users choose visible tabs in Settings. The macOS build is 111001;
the Windows x64 packaging target is 1.11.1, build 11101. Swift and Web retain
their existing release versions.

Platform identity never becomes a fourth version component. It belongs in the
component tag and artifact name:

| Component | Release | Tag | Channel |
| --- | --- | --- | --- |
| Python stable (macOS Apple Silicon) | `1.12.10` | `python-v1.12.10` | stable |
| Python stable (Windows x64) | `1.12.10` | `python-v1.12.10` | stable |
| Swift stable | `1.12.10` | `swift-v1.12.10` | stable |
| Web | `1.10.4` | `web-v1.10.4` | stable |

Published downloads and checksums are available from the repository
[Releases page](https://github.com/KaiCao2003/RF-Map-Viewer/releases). The root
[`README.md`](../README.md#downloads) links directly to each component archive.

Swift 1.12.10 (macOS build 112010) aligns the viewer with Python 1.12.10.
It supports the API 7 catalog, native ROI and File Labels editors, ACG and
CCG, companion generation, Figure Studio and live Detect RF overlays.
Detect RF uses the full Python desktop runtime. See the
[Swift release notes](swift-stable.md) and [comparison checks](../swift/PARITY.md).

Web 1.10.4 adds optional CCG, ROI annotation, and probe/waveform generation through **Add-ons…** on the welcome screen and in each document.

Python stable 1.11.0 adds Figure Studio with draggable/resizable preset frames,
saved `.rfmlayout` compositions, current-unit previews, and per-unit export
scaling. It also updates saved settings, HD Class 3 compatibility, and the
Close All/Welcome lifecycle. Web 1.10.3 includes the non-export viewer updates and keeps editing and dialog
keyboard commands scoped to the focused control.

Python stable 1.10.4, Swift 1.10.3, and Web 1.10.2 align HD tuning and RF azimuth
as clockwise angles: RF −90° corresponds to HD 270°, RF 90° to HD 90°, and 0° to 0°.
Centered line plots preserve the angle sign, and polar curves and labels agree
on screen and in exports. HD plots have opaque white backgrounds; source TC
data is unchanged. Python stable uses macOS build 110004; Swift uses build 110003.
Python 1.10.4 and Swift 1.10.3 include compact welcome windows with native
macOS recent documents. The Python Cross-correlogram utility stays open when
RF document windows close.

Python stable 1.10.3 adds probe-panel drag selection with a live rectangle and
nearest-visible-unit selection. Its macOS app includes a standalone
cross-correlogram utility for two or three units, with PNG export.

Python and Swift 1.10.2 and Web 1.10.1 restore compatibility with JSON and
indexed RF files that omit descriptive count/occupancy markers or the redundant
occupancy-size field. Explicit conflicting markers and sizes are rejected;
raw integer counts, required response-unit and normalization markers, and
actual occupancy data retain their checks. The input files are unchanged.
Swift also handles macOS URL-open events directly, so opening an RF document
from Finder loads that document instead of leaving the initial file chooser open.
Its waveform discovery stops at the filesystem root for Finder file-reference
URLs, avoiding a loading freeze after document decoding.
Windows remained at 1.10.0 for those patches.

Python and Swift 1.10.1 repair keyboard behavior, RF color scales, missing
exposure during smoothing, and progressive-loading consistency and performance.
Swift time grouping now uses physical bin edges as Python does. Python validates
the shared raw-count contract and preserves large integer counts. See the
[parity report](python-swift-parity-1.10.1.md) for reproducible cases and impact.
Those patch releases targeted macOS arm64; Windows and Web stayed at 1.10.0.

Stable 1.10.0 aligns Python, Swift, and Web on indexed version-2 RF input,
progressive unit caching, RF window subtraction, display shortcuts, and the
shared Delay/RGB display and export semantics. Python ships macOS arm64 and
Windows x64 packages.

Python 1.9.9 separates viewer responsibilities into focused modules, removes
internal fallback branches, consolidates historical tests, and adds a macOS
Apple Silicon PR regression check for the stable viewer.

Python 1.9.8 aligns exported Delay/RGB maps with the live GUI, shares and caches
temporal display calculations, and limits waveform loading to one active
read plus the latest pending selection. The stable macOS package does not
require HDF5.

Python 1.9.7 added RF window subtraction with saved defaults, gray NaN display
for negative differences, and shortcuts for display options and the zero-bin
unit filter. Its macOS package retains the existing input contract.

Stable 1.9.6 introduced the coordinated companion-parity release for the current regular
`RFmapping_core.m` output. Python, Swift, and Web require raw spike counts plus
the spatial `occupancyTimeSec` matrix, normalize firing rate as
count/occupancy, and start in firing-rate mode. Earlier occupancy-free or
already-normalized RF payloads are intentionally outside this release.
Python, Swift, and Web additionally ship exact positive tuning-session
selection, the schema-v4 SpikeInterface waveform viewer/exporter, and matching
rectangle/polar and palette keyboard shortcuts.

Each active component records a `feature_generation_offset` from the Python
stable reference. Swift uses offset `0` for its `1.12.x` release, and Web
uses offset `-2` for its `1.10.x` release. The manifest records released
versions independently of unreleased source updates.

`versions.json` is the canonical machine-readable manifest. Validate every
runtime, package, and build declaration from the repository root with:

```sh
python3 release/verify_versions.py
```

Pushing one exact component tag invokes only that component's release jobs.
The Python stable jobs build and test the macOS arm64 archive and the Windows
x64 installer. Each numeric Windows VERSIONINFO component fits in 16 bits.
Version 1.12.10 uses Windows build 11210 and macOS build 112010.

Manual workflow dispatch builds candidates without publishing a tag or GitHub
Release. Selecting `python-stable` runs its macOS job, plus Windows when the
recorded versions match. Select `python-stable-windows` to build only Windows
from the chosen packaging commit:

```sh
gh workflow run component-release.yml --ref <packaging-branch> \
  -f component=python-stable-windows
```

For a Windows follow-up to an existing release, verify the tested installer
and attach its setup EXE to that release. Compare the downloaded file's SHA-256
with the build artifact and GitHub asset digest. Record the Windows build
commit in the release notes.

## Detect RF analysis runtime

The Python macOS and Windows builds bundle the analysis revision pinned in
`python/requirements-detect-rf.txt`. Detect RF uses the bundled whole-map,
bottom-two-row and Gaussian detectors. When updating the pinned revision,
keep the source-install extra in `python/pyproject.toml` in sync.

## Hosted desktop help

The public [RF Map Viewer user guide](https://research.kaicao.me/rfmapping/help)
is built from the User Guide section of `python/README.md`. On the build host
with `markdown-it-py` installed, run the following from the repository root.

```sh
python release/build_help.py .build/hosted-help/help.html
```

Install the generated file atomically as `/var/www/rfmapping-help/help.html`
on the research publication host. The exact Nginx route `/rfmapping/help`
serves it as HTML. Check that the public response has the generated file’s
SHA-256 and a `text/html` content type.
