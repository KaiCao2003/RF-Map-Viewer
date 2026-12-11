# Desktop output workspaces

An output provider registers one stable package ID, a three-part version, its minimum API version and `"contributes": ["output_workspace"]` in its catalog entry. Output workspaces require API 6. The Python figure preparation service requires API 7. **File → Export Figures…** and the document’s export button discover installed providers. With one provider they open it directly. With several providers the viewer asks which one to open. With none enabled they offer Add-ons. Use **Disable Output** in Add-ons to hide a provider while retaining its installation. **Enable Output** restores it. Removing the package takes it out of discovery. An already open studio holds its own snapshot and can finish work.

## Python

Implement `open_output(request)` at the ZIP’s package root and return a Tk Toplevel parented to `request.parent`. Capture `session = request.output_session()` when the workspace opens. It holds that document’s display settings, unit pool and selected companions. `request.current_unit_id` and `request.initial_plot_kind` identify the selection that opened the studio. API 6 workspaces can still use the original `request.data` and `request.snapshot` fields.

For API 7 workspaces, submit jobs from the Tk thread. The workers prepare and render figures. In this example `destination` is the output directory chosen by the user.

```python
from rfmapping_viewer.figure_export import ExportPage, PlotKind, PlotSpec

session = request.output_session()
page = ExportPage("RF", (PlotSpec(PlotKind.RF_CARTESIAN),))
unit_id = request.current_unit_id
if unit_id is not None:
    preview = request.jobs.submit_preview(
        lambda: session.prepare_preview(unit_id, page).render()
    )
    export = request.jobs.submit_export(
        lambda: session.prepare_export((unit_id,), (page,)).write("png", destination)
    )
```

Poll the preview future from Tk. For export completion or error messages, pass `on_done=callback` to `submit_export`. The host keeps the document open until it delivers the completed future to the callback on the Tk thread. Without a callback the host releases the document when the worker finishes.

Preview prepares only the chosen unit and page. Export uses shared limits across the selected units by default. Pass `normalize_per_unit=True` for separate limits. Preparation accepts an optional `cancelled` callback. The host records the scaling and source provenance and verifies the input identities before publishing. Use `session.with_snapshot(snapshot)` to restore a saved layout while earlier work finishes on its captured inputs.

Advanced Output 1.1.0 uses the Python API 7 service. Version 1.0.1 supports signed limits on API 6. Version 1.0.0 records unsigned per-unit color limits in the export manifest. Saved `.rfmlayout` files retain the selected Sum palette and both RF windows. Restoring an A − B layout applies the signed palette and recomputes its limits from the active dataset.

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
python release/build_addons.py dist/python-api7-candidate/addons
rfmapping-viewer --install-addon dist/python-api7-candidate/addons/addons-v3.json advanced_output
```

The current Swift viewer accepts add-on APIs through version 6. To use Advanced Output in both viewers on macOS, install version 1.0.1 from an API 6 catalog via **Utilities → Manage Add-ons… → Sources → Open Local Catalog…**. The default macOS profile keeps one installed version per package ID. Replacing it with version 1.1.0 makes that provider available only in the API 7 Python viewer.

Both installers verify the archive against the catalog SHA-256. A local installation records its catalog file URL as its publisher. Update it from the same path with a higher package version. Remove the local copy before switching to a different publisher. Use the publisher’s HTTP(S) catalog URL to subscribe to future online updates. The [Python desktop add-on API](python-addons.md) documents catalog generation and hosting for other providers.
