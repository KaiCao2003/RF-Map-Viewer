# Python desktop add-on API

An add-on declares its API version and contributions in `addons/catalog.json`.
API versions 1 and 2 support commands and file labels. API 3 also supports
extensions that operate on open documents.

| Contribution | Function in the package's `__init__.py` | When the host calls it |
| --- | --- | --- |
| `command` | `open_tool(host)`, or `session.open_tool()` for a workspace extension | The user invokes the add-on. Return a Tk Toplevel for the viewer to manage, or `None`. |
| `file_labels` | `file_labels(host, document)` | The viewer needs display labels for an open RF document. Return a tuple or list of strings. |
| `workspace` | `activate_workspace(host)` | The viewer activates an installed extension. Return a session object implementing the hooks below. Requires API 3. |

For example, a menu command alone uses `"api_version": 1, "contributes": ["command"]`.
File Labels combines `command` and `file_labels` in API 2. Window Sync uses
`"api_version": 3, "contributes": ["command", "workspace"]`. Both its menu
and its toolbar button call the same session's `open_tool()`.

## Host services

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
- `session.event(event, document, value=None)` receives `ready` (including
  reload), `closed`, `changed` (local view state), `units_changed` (visible
  units), and `settings` (with the applied `ViewerSettings` as `value`).
  A `units_changed` event with document `None` refers to the whole workspace.
- `session.navigation_units(document)` returns an ordered sequence of unit
  IDs to navigate, or `None` to defer. The host uses the first supplied sequence.
- For a workspace with a `command` contribution,
  `session.toolbar_action(document)` returns the button's
  `(label, enabled, status_text)`, or `None` to omit it.

A handle's `capture()` returns a `ViewerSyncState`. Use `apply(state)` for a
full view or `apply(state, fields)` for selected changes. `changed_fields()`
compares two snapshots and `merging()` applies selected changes to a snapshot.
Unit selection uses cluster IDs and timeline selections use milliseconds.
`apply_settings(settings)` applies settings to a view for the session.
`select_unit(unit_id, unavailable=False)`, `restore_selection()`, and
`refresh_units()` update local navigation. View changes may trigger callbacks,
so a session that forwards changes should guard against sending them back.

## Publish a catalog

Put the package in `addons/<id>/`. Give its manifest entry a name,
description, semantic version, API version, and contribution list. The
optional `symbol` and `tint` fields control its macOS catalog presentation.
Increment its package version whenever its code changes.

The `addons-vX.Y.Z` tag workflow builds each ZIP together with its SHA-256
digest and publishes the release assets. The desktop checks the online
catalog when Add-ons opens and whenever the user chooses Check for Updates.
Installing, updating, and removing providers refreshes the open documents.
Installed packages work offline.

`addons-v2.json` is the full catalog. Hosts that encounter a future API
version or unknown contribution display its compatibility requirement.
`addons.json` is the compatibility index for older viewers. Set the source
manifest flag `legacy_compatible` only for command packages that also work
with the old `open_tool(application)` host. Both indexes use the same ZIPs
and release tag. The catalog version and the viewer version advance independently.
