# Python desktop add-on API

An add-on declares what it contributes in `addons/catalog.json`. API
versions 1 and 2 support two hooks. A package can provide either or both.

| Contribution | Function in the package's `__init__.py` | When the host calls it |
| --- | --- | --- |
| `command` | `open_tool(host)` | The user invokes the add-on from Utilities. Return a Tk Toplevel for the viewer to manage, or `None`. |
| `file_labels` | `file_labels(host, document)` | The viewer needs display labels for an open RF document. Return a tuple or list of strings. |

For example, a menu command alone uses `"api_version": 1, "contributes": ["command"]`.
File Labels declares both contributions. The host discovers hooks from the
installed manifest. Another provider can supply either hook under a new ID.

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
