# Python desktop add-on API

An add-on declares its API version and contributions in its publisher's JSON catalog.
API versions 1 and 2 support commands and file labels. API 3 also supports
extensions that operate on open documents. API 4 adds shared tab groups,
view activation and keyboard commands. API 5 adds native RF snapshots and overlays. API 6 adds output workspaces that receive frozen figure inputs.
API 7 adds per-document recording and display queries, typed workspace events,
and host-managed figure preparation and export.

| Contribution | Function in the package's `__init__.py` | When the host calls it |
| --- | --- | --- |
| `command` | `open_tool(host)`, or `session.open_tool()` for a workspace extension | The user invokes the add-on. Return a Tk Toplevel for the viewer to manage, or `None`. |
| `file_labels` | `file_labels(host, document)` | The viewer needs display labels for an open RF document. Return a tuple or list of strings. |
| `workspace` | `activate_workspace(host)` | The viewer activates an installed extension. Return a session object implementing the hooks below. Requires API 3. |
| `output_workspace` | `open_output(request)` | A user opens this provider from Export Figures. Return a Tk Toplevel. Requires API 6. |

For example, a menu command alone uses `"api_version": 1, "contributes": ["command"]`.
File Labels combines `command` and `file_labels` in API 2. Fast Switch uses
`"api_version": 7, "contributes": ["command", "workspace"], "shortcut": "Primary+J"`.
The menu, shortcut and toolbar button call the same session's `open_tool()`.

| Feature to build | Minimum API | Public interfaces |
| --- | --- | --- |
| Open a tool or show computed labels | 1 | `open_tool(host)`, `file_labels(host, document)`, `host.active_document()`, `host.root`, `host.data_dir` |
| Edit the RF file's custom labels | 2 | `document.file_labels`, `document.source_identity.verify_path()`, `host.labels_saved(path)` |
| Synchronize views or customize unit navigation and toolbar actions | 3 | `activate_workspace(host)`, `host.workspace_documents()`, `document.capture()`, `document.apply()`, session events |
| Compare grouped tabs or bind a keyboard command | 4 | `document.group_documents()`, `document.metadata_value()`, `document.activate()`, `host.set_document_group()`, `shortcut` |
| Analyze a unit's RF counts and preview a mask | 5 | `document.rf_selection()`, `document.rf_detection_input()`, `document.set_rf_overlay()`, `document.clear_rf_overlay()` |
| Open a figure workspace on frozen inputs | 6 | `open_output(request)` |
| Read the bound window's recording, loaded companions and displayed RF | 7 | `document.recording_context()`, `document.displayed_rf_map()` |
| Preview or publish a figure using the viewer's scaling and provenance | 7 | `request.output_session()`, `request.jobs` |

See the [output workspace contract](output-workspaces.md) for Figure Studio, native page recipes and local installation.

The viewer runs installed Python packages with the desktop user's file access.
The contribution list specifies which functions the viewer calls. File Labels
limits its source edits to `rfmapFileLabels` metadata. The RF analysis inputs
are read-only, and Detect RF writes results to a separate file.

## Build and try your first add-on

The [Document Info example](../python/examples/addon-source) is a complete
publisher source. Its `catalog.json` maps one stable ID to display metadata,
a version, the hooks it contributes and the files to include. Each ID has its
own package directory. Document Info implements `open_tool(host)`, reads
the current document and returns a Tk window. It also works from Welcome.

From a checkout with Python 3.11 or newer, copy the example and build it:

```sh
python -m pip install ./python
cp -R python/examples/addon-source my-addons
rfmapping-addon-build my-addons/catalog.json dist/my-addons
python -m http.server 8000 --bind 127.0.0.1 --directory dist/my-addons
```

In **Utilities → Add-ons… → Sources → Add Source…**, enter
`http://127.0.0.1:8000/addon_list.json`. Install **Document Info** and open
it from **Utilities**. To try a change, edit
`my-addons/document_info/__init__.py`, increase its three-part version in
`catalog.json`, rerun the build command, then click **Check for updates** and
**Update**. The build prints the generated catalog path.

For your own tool, rename the ID and matching package directory, give it a
display name and description, and choose the lowest API version that provides
its hooks. List each module and resource in `files` using a path relative to
the package root. The builder packages those files, verifies the manifest and
computes each archive's SHA-256. It preserves existing versioned archives
and writes the catalog after all archives are ready. Add another ID to the
same manifest to publish a second tool.

Share your add-ons by uploading the versioned ZIPs and then `addon_list.json`
to the same HTTPS directory. Give colleagues the public catalog URL to paste
into **Add Source…**. Publishing requires write access to your chosen host.
The viewer needs only read access.

## Host services

### Query the document behind a tool

Keep the `WorkspaceDocument` received when the tool opened. Two windows can
show the same RF path with different units, companion selections and display
options. Call both methods on the Tk thread.

`document.recording_context()` returns an immutable `AddonDocument` snapshot
with the RF path and identity, resolved probe name, labels, shank IDs and the
selected cluster ID. The `tuning_path`, `probe_positions_path`,
`probe_channels_path` and `waveform_manifest_path` attributes identify
already loaded companions. A value of `None` means there is no loaded path
for that field. Reading the context performs no file discovery or loading.
The method returns `None` once the document is unavailable.
With synchronized navigation the selected ID can belong to another window's recording. A window that lacks the selected unit returns `None` from `displayed_rf_map()`.

`document.displayed_rf_map()` returns a `DisplayedRFMap` for a selected
local unit, or `None` if there is none. Its `unit_id` is the cluster ID.
`unit_index` is its zero-based index in this recording. `values` gives
detached rows in rectangular display order, including the document's Y
orientation. Cells without data are `None`; sampled zeros are numeric zeros.
`x_groups` and `y_groups` map displayed cells to inclusive source indices.
Each RF window has `bins` (inclusive) and `bounds_ms` (measured outer edges).

```python
response = document.displayed_rf_map()
if response is not None:
    first_cell = response.values[0][0]
    unit = response.unit
    limits = response.bounds
```

`window` describes A. An optional `subtract_window` describes B. The result
includes the effective palette, display limits and unscaled data extrema
(`value_bounds`). Rate maps use each window's own presentation-based exposure.
Subtraction preserves negative differences. For a detector operating on
native counts, use the single-window detection interface below.

For RF detection, `document.rf_selection()` identifies the source, selected
unit and native time-bin boundaries. `document.rf_detection_input()` returns
that selection, a read-only single-window count map, and the horizontal
period in native units when the recording covers a full turn. Capture it on
the Tk thread before starting a worker. Both calls require presentation
counts and a single RF window. `document.time_bin_edges` exposes every source
time edge in seconds.

Use `document.set_rf_overlay(selection, mask, center, overlap=None)` on the
Tk thread with native `(y, x)` masks. `center` and optional `overlap` must be
subsets of `mask`. Clear the preview with `document.clear_rf_overlay()` when
the tool closes.

The API types live in `rfmapping_viewer.addon_api`. Hooks run on the Tk main
thread. Keep label generation fast and return an empty tuple for documents
without relevant metadata.

- `host.root` is the Tk parent for windows.
- API 2 Tk editors can call `configure_workspace_styles(window)` from
  `rfmapping_viewer.macos_style`. Its `surface`, `label`, `heading`,
  `caption`, `button`, and `action` attributes name ttk styles. A multiline
  Tk text widget can use the `field` and `foreground` colors inside a
  ttk frame with the `input_frame` style. Set the frame's `focus` state
  when the text widget receives focus.
- `host.active_document()` returns the current RF document or `None` when
  Welcome is active. A document exposes its `path`, optional `probe_name`,
  and a tuple of known `shank_ids`. Shank IDs retain their source numbering.
  A label provider receives its target document as a parameter so it also works
  when refreshing a background document.
- In API 2, `document.file_labels` contains the saved custom labels. A missing
  field yields `None` and an empty list yields an empty tuple.
  `document.source_identity.verify_path()` checks that the loaded source is
  still current before an editor saves a change.
- `host.data_dir` is a writable per-user directory for this add-on. It
  persists through updates, uninstall, and reinstall. API 1 label editors
  can continue storing their local labels here.
- `host.refresh_labels()` asks the viewer to refresh labels stored in an
  add-on's profile.
- In API 2, `host.labels_saved(document.path)` notifies all views after a
  successful atomic replacement of the RF file's label metadata. They
  reopen the file and capture its new identity for subsequent exports.
  Existing Figure Studio sessions keep their frozen source snapshots.
- `host.open_crosscorrelogram(window_type)` and
  `host.open_roi_annotation(window_type)` open the corresponding scientific
  tool with the current recording context.

The host merges labels in provider order and displays each distinct label
once. Errors from an individual provider appear in the Python log. Utilities
installations made before the versioned API retain their original
`open_tool(application)` calling convention.

## Workspace sessions in API 3

A workspace extension keeps its state in the session returned by
`activate_workspace(host)`. The same session serves all windows and tabs.
When the user removes or updates the package, the viewer detaches the old
session and calls its `close()`. Use this hook to close any open editors,
release document references and undo temporary navigation overrides. An
updated package receives a fresh session.

- `host.workspace_documents()` lists ready document views. Each view has a
  stable handle, even when two views show the same file. The handle exposes
  its Tk `parent`, RF `path`, display `labels`, `unit_ids`, filtered
  `visible_unit_ids`, and `grid_axes` in x, y order.
- `host.active_workspace_document()` returns the active handle or `None`.
  `host.refresh_workspace_controls()` refreshes contributed toolbar actions
  for documents already open.
- In API 7, `session.on_workspace_event(event)` receives a frozen
  `WorkspaceEvent`. Import `WorkspaceEvent` and `WorkspaceEventKind` from
  `rfmapping_viewer.addon_api`. The kinds are `ready` (also after reload),
  `closed`, `changed` (local view controls), `units_changed` (visible units),
  `settings` and `groups_changed`. A document event carries the originating
  `document` and scope `"document"`. Workspace-wide updates carry
  `document=None` and scope `"workspace"`.
- For `changed`, `event.state` is the captured view and `event.changed_fields`
  lists the local control groups that changed, including controls excluded
  from synchronization. Examples are `unit`, `rf_range`, `palette`, and
  `timeline_scroll`. If a prior snapshot is unavailable, all field groups are
  reported. For `settings`, `event.settings` is the applied `ViewerSettings`
  and `changed_fields` contains changed settings attribute names. Other event
  kinds use an empty field set. Sync can update another view in the same
  dispatch. A tool following several documents can coalesce its reads after
  idle to see the resulting selections.
- Packages declaring API 3–6 continue to receive
  `session.event(event_name, document, value=None)` for the same events.
- `session.navigation_units(document)` returns an ordered sequence of unit
  IDs to navigate, or `None` to defer. The host uses the first supplied sequence.
- For a workspace with a `command` contribution,
  `session.toolbar_action(document)` returns
  `WorkspaceToolbarAction(label, enabled, status_text)`, or `None` to omit it.
  This API 7 value supports tuple unpacking. The earlier three-item tuple is
  still accepted.

A handle's `capture()` returns a `ViewerSyncState`. Use `apply(state)` for
all controls enabled in **Settings → Sync**, or `apply(state, fields)` for a
subset. `changed_fields()` includes newly enabled controls and reports a
`sync_fields` change when the selection changes. `merging()` updates the
shared snapshot. Capture the receiving document's new baseline after applying
changes so it reflects that document's supported values.
Unit selection uses cluster IDs and timeline selections use milliseconds.
`apply_settings(settings)` applies settings to a view for the session.
`select_unit(unit_id, unavailable=False)`, `restore_selection()`, and
`refresh_units()` update local navigation. View changes may trigger callbacks,
so a session that forwards changes should guard against sending them back.

## Groups and view activation in API 4

A named, colored tab group can contain documents in several native windows.
The viewer owns its membership. Window Sync follows that membership while
installed. Fast Switch reads the same group to find comparison pairs.

- `document.tab_group` is a stable read-only handle with `name` and `color`,
  or `None`. Group identity survives renaming and recoloring. Compare handles
  by identity since distinct groups may share a name.
- `document.group_documents()` lists ready views in that group across all
  windows. For an ungrouped document it returns the ungrouped tabs in its own
  window. It returns an empty tuple for a closed document.
- `host.set_document_group(owner, partners)` groups the owner with exactly
  the supplied ready partners. It reuses the owner’s current group or creates
  one. An empty selection detaches the owner.
  `host.leave_document_group(document)` removes one member.
- API 4–6 workspace sessions receive `event("groups_changed", None, None)`
  on activation. API 7 delivers `WorkspaceEventKind.GROUPS_CHANGED` through
  `on_workspace_event`. Group edits also send this event after updating membership.
  Read the current groups at that point. A session can keep comparison state
  keyed by group identity and release it in `close()`.
- `document.metadata_value(key)` reads a scalar from the loaded RF header
  without reopening the file. Missing fields and compound values yield `None`.
- `document.selected_unit_id` is a recorded cluster ID.
  `can_select_unit(unit_id)` checks the local recording and active filters.
  `select_visible_unit(unit_id)` returns whether the selection is available.
  `activate()` brings the document’s window and tab forward, returning
  `False` when the view has closed.
- A workspace command can declare one optional shortcut. `Primary+J` is
  ⌘J on macOS and Ctrl+J elsewhere. The host lists supported keys in
  `ADDON_SHORTCUT_KEYS`. Reserved keys and competing assignments leave the
  commands accessible from the menu.

## Publish a JSON source

Give users a stable HTTP or HTTPS URL that returns the catalog JSON. One source
can list several add-ons. Each `id` is unique within that list. Catalog
`schema` identifies the index format, `api_version` selects the viewer hooks,
and `version` identifies the specific package bytes. Authors can validate
the fields against the [catalog schema](addon-catalog.schema.json).

This example describes a formatter that edits files in place. Replace the
illustrative digest with the SHA-256 of the complete downloadable archive.

```json
{
  "schema": 3,
  "download_base_url": "packages/",
  "addons": [
    {
      "id": "prettier",
      "name": "Prettier",
      "description": "Format the selected JSON file in place.",
      "install_message": "Formatting permanently rewrites the selected file. Back it up first.",
      "download_url": "prettier.addon",
      "version": "1.0.1",
      "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "api_version": 1,
      "contributes": ["command"]
    }
  ]
}
```

- A source at `https://example.org/tools/catalog.json` resolves the example
  package to `https://example.org/tools/packages/prettier.addon`. The optional
  `download_base_url` is a directory relative to the subscribed URL or an
  absolute URL. Omitting it uses the catalog directory.
- Each entry can also use a complete `download_url`, including a GitHub
  release-asset URL. Published viewer indexes use `asset` as the relative
  filename. An explicit `download_url` takes precedence.
- Omit `install_message` or set it to `""` for an ordinary installation.
  The viewer displays a nonblank message as plain text before downloading
  an install or update. Cancel keeps the current installation.
- Both `.addon` and `.zip` contain a ZIP archive with `__init__.py` at its
  root. Place supporting modules and resources beside it and use relative
  Python imports. Downloads may be up to 64 MiB, with 256 MiB unpacked.
- The digest is 64 lowercase hex characters. The viewer verifies the archive
  before installing it and again before loading its Python module from disk.
  The checksum verifies the bytes supplied by the selected publisher. Install
  executable packages from sources you trust.

For a single-module command, run these commands from the directory containing
the add-on's `__init__.py`. They create the package and print the digest for
the catalog.

```sh
mkdir -p packages
python -m zipfile -c packages/prettier.addon __init__.py
python -c "import hashlib, pathlib; print(hashlib.sha256(pathlib.Path('packages/prettier.addon').read_bytes()).hexdigest())"
```

Publish the archive first, then publish the updated JSON with its version and
digest. The viewer accepts an update from the catalog URL recorded at install.
Changing a package's contents requires a newer three-part version. Removing a
source leaves its packages available in **Sources → Installed add-ons**.

## Publish the official catalog

Put the package in `addons/<id>/`. Give its manifest entry a name,
description, semantic version, API version, and contribution list. The
optional `symbol` and `tint` fields control its macOS catalog presentation.
Increment its package version whenever its code changes.

Python API 7 first checks `addons-api7.json` on the official static host.
If it is unavailable the viewer reads the API 7 index on GitHub Releases. The
`addons-vX.Y.Z` tag workflow builds each ZIP with its SHA-256 and publishes
the indexes and archives together. If GitHub is also unreachable the viewer uses the
[static compatibility catalog](https://research.kaicao.me/static/rfmapping/addon_list.json).
Both locations share the official install
identity, so existing installs receive updates. The desktop checks the online
catalog when Add-ons opens and whenever the user chooses Check for Updates.
Installing, updating, and removing providers refreshes the open documents.
Installed packages work offline.

`addons-api7.json` is the current Python catalog. `addons-v3.json` serves
API 4–6 viewers with matching package versions and SHA-256 digests.
`addons-v2.json` serves API 2/3 viewers and includes the last compatible
Window Sync archive. Viewers show a compatibility requirement for future
API versions. The legacy `addons.json` index includes only packages marked
`legacy_compatible` that also work with the old `open_tool(application)` host.
All four indexes and their ZIPs are published under one add-on release tag.
The catalog and viewer versions advance independently.
