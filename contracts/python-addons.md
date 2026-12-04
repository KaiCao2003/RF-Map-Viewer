# Python desktop add-on API

An add-on declares its API version and contributions in `addons/catalog.json`.
API versions 1 and 2 support commands and file labels. API 3 also supports
extensions that operate on open documents. API 4 adds shared tab groups,
view activation and keyboard commands. API 5 adds native RF snapshots and overlays.

| Contribution | Function in the package's `__init__.py` | When the host calls it |
| --- | --- | --- |
| `command` | `open_tool(host)`, or `session.open_tool()` for a workspace extension | The user invokes the add-on. Return a Tk Toplevel for the viewer to manage, or `None`. |
| `file_labels` | `file_labels(host, document)` | The viewer needs display labels for an open RF document. Return a tuple or list of strings. |
| `workspace` | `activate_workspace(host)` | The viewer activates an installed extension. Return a session object implementing the hooks below. Requires API 3. |

For example, a menu command alone uses `"api_version": 1, "contributes": ["command"]`.
File Labels combines `command` and `file_labels` in API 2. Fast Switch uses
`"api_version": 4, "contributes": ["command", "workspace"], "shortcut": "Primary+J"`.
The menu, shortcut and toolbar button call the same session's `open_tool()`.

## Host services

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
- All API 4 workspace sessions receive `event("groups_changed", None, None)`
  on activation. Group edits also send this event after updating membership.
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

`addons-v3.json` is the full catalog for viewer 1.12 and later.
`addons-v2.json` serves API 2/3 viewers and includes the last compatible
Window Sync archive. Viewers show a compatibility requirement for future
API versions. The legacy `addons.json` index includes only packages marked
`legacy_compatible` that also work with the old `open_tool(application)` host.
All three indexes and their ZIPs are published under one add-on release tag.
The catalog and viewer versions advance independently.
