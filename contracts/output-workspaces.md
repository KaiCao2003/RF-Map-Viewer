# Desktop output workspaces

An output provider registers one stable package ID, a three-part version, `"api_version": 6` and `"contributes": ["output_workspace"]` in its catalog entry. **File → Export Figures…** and the document’s export button discover installed providers. With one provider they open it directly. With several providers the viewer asks which one to open. With none enabled they offer Add-ons. Use **Disable Output** in Add-ons to hide a provider while retaining its installation. **Enable Output** restores it. Removing the package takes it out of discovery. An already open studio holds its own snapshot and can finish work.

## Python

Implement `open_output(request)` at the ZIP’s package root and return a Tk Toplevel. Calls run on the Tk thread. Build scientific plots from `request.data` and `request.snapshot`. The former holds the RF document’s figure snapshot, and the latter holds the selected display settings, filter membership and companions. `current_unit_id` and `initial_plot_kind` identify the selection that opened the studio. Use `request.parent` as the window parent and `request.application_root` for application-level export tasks. Revalidate disk-backed inputs before publishing a figure. The supplied Advanced Output implementation handles caching, provenance and cancellation in its workspace.

Use Advanced Output 1.0.1 or later to open Figure Studio with the signed RF viewer. Version 1.0.0 records unsigned per-unit color limits in the export manifest. Update a local installation from its original catalog path. Saved `.rfmlayout` files retain the selected Sum palette and both RF windows. Restoring an A − B layout applies the signed palette and recomputes its limits from the active dataset.

## Native macOS

Include `output.json` at the root of the same ZIP. The native host reads the descriptor from the verified package. Schema 1 opens the native figure composer with a provider-defined initial page. It accepts an ordered list of plots, including repeats, and an optional page style.

```json
{
  "schema": 1,
  "workspace": "figure-studio",
  "first_page": {
    "name": "RF and timeline",
    "plots": ["current-view", "timeline.current"],
    "style": "Slides / poster"
  }
}
```

`current-view` follows the active plot. Other supported IDs are `rf.cartesian`, `rf.polar`, `delay.cartesian`, `delay.polar`, `rgb.cartesian`, `rgb.polar`, `timeline.current`, `hd.line`, `hd.polar`, `probe` and `waveform.local_average`. Styles are `Detailed` and `Slides / poster`. The native workspace freezes the source, unit pool and available companion data when opened. A missing or unsupported descriptor produces an error before the studio opens.

## Install a local release

From a source checkout, build the versioned archives and catalog in a new folder.

```sh
python release/build_addons.py dist/local-addons
rfmapping-viewer --install-addon dist/local-addons/addons-v3.json advanced_output
```

In Swift, use **Utilities → Manage Add-ons… → Sources → Open Local Catalog…**, choose the same `addons-v3.json`, and install **Advanced Output**. On macOS either installer makes the package available to both viewers. Both installers verify the archive against the catalog SHA-256. A local installation records its catalog file URL as its publisher. Update it from the same path with a higher package version. Remove the local copy before switching it to a remote publisher. Use the publisher’s HTTP(S) catalog URL to subscribe to future online updates. The [Python desktop add-on API](python-addons.md) documents catalog generation and hosting for other providers.
