# Agent Instructions

## Scope and execution

- Viewers and exports live here; scientific RF/MATLAB analysis belongs in
  `../rfmapping`, GLMs in `../glm`. Do not import through sibling source paths.
- Default to Python/Tk macOS Apple Silicon under `python/`. Modify or validate
  Swift, Web, or Windows only when explicitly requested.
- Read untracked `.env.local` for the actual host, data root, and deployment
  root. Execute project code only on `RFMAPPING_REMOTE_HOST`, from
  `~/Developer/rfmapping_gui`, using `~/.virtualenvs/rfmapping`; never locally.
  Compare local and remote revisions/files before validating or copying work.

## Entrypoints and contracts

- The Python viewer entrypoint is `python/rfmapping_gui.py`, also exposed as
  `rfmapping-viewer`. Shared viewer code lives in `python/rfmapping_viewer/`.
  The separate Free-Moving HDF5 alpha is retired; historical Git tags preserve
  it. Use `python/README.md` and `release/README.md` for build/validation instructions.
- Reuse the existing viewer modules before expanding application entrypoints.
  `python/script/render_session_overlay.py` is a standalone session/EBC HTML
  renderer; scientific reconstruction and new EBC video exports belong in RF.
- Check a Codex Run action's target and host before using it. A generic Run or
  build script is not evidence that it selects the stable app or remote host.
- Current Python RF inputs are JSON or indexed NPZ. The `.rfmap` extension
  alone does not establish compatibility with historical formats.
- Scientific RF values, HD/TC `.tc`/JSON, probe `.probe`/CSV, and waveform
  companions are read-only. Saving in the File Labels add-on may update only
  `rfmapFileLabels` metadata inside the chosen RF file. Configured
  `RFMAPPING_DATA_ROOT` is authoritative. Consult
  `contracts/rf-json.md` for the current RF contract.
- Python Hz values use `counts / (stimulusPresentationCounts × response-window
  seconds)`. Occupancy describes stimulus display time, not response exposure.
  Files without presentation counts remain viewable in Spike count mode.
- Keep `python/`, `swift/`, and `web/` independently identifiable. Reuse file
  contracts without introducing runtime dependencies on the analysis checkout.

## Display, evidence, and deployment

- Inspect full `timeBinEdges` for pre-stimulus responses; negative/late bins
  may overlap adjacent stimuli about 100 ms apart. Plot range affects the 2-D
  RF map only, unless a dedicated timeline control explicitly filters time.
- Scientific figures and exports use opaque white backgrounds and dark labels;
  set Matplotlib figure/axes/savefig face colors to white and transparency off.
- Preserve existing diagnostics and validation evidence. Never commit recording
  inputs, local configuration, or built packages; see `PRIVACY.md`.
- Source cleanup or relocation does not authorize changes to the live Web
  deployment, including renaming, restarting, or replacing its service.
