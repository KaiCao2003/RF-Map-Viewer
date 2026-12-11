"""Read-only file metadata exposed to document add-ons."""

import re
from pathlib import Path

from rfmapping_viewer.addon_api import AddonDocument
from rfmapping_viewer.companions import probe_name_for_json


def _probe_name(value):
    match = re.fullmatch(r"(?:probe[ _-]*)?([a-z]|[0-9]+)", str(value), re.IGNORECASE)
    return f"Probe{match[1].upper()}" if match else None


def document_snapshot(data, geometry, *, selected_unit_id=None, tuning_path=None):
    metadata = data.metadata
    path = data.path
    probe = _probe_name(metadata.get("probe", metadata.get("probeNumber")))
    shanks = metadata.get("shankIds", metadata.get("shankId", metadata.get("shankNumber")))
    shanks = shanks if isinstance(shanks, (tuple, list)) else (shanks,)
    shanks = {int(value) for value in shanks if str(value).isdecimal()}

    # Named probe/shank tokens also occur in exported filenames and directory names.
    for index, part in enumerate((path.stem, *(parent.name for parent in path.parents))):
        if probe is None:
            match = re.search(r"(?<![a-z0-9])probe[ _-]*([a-z]|[0-9]+)(?![a-z0-9])", part, re.I)
            if match:
                probe = _probe_name(match[1])
            elif index == 0:
                # Older RF exports end in "_A" or "_B" without the word "probe".
                probe = probe_name_for_json(Path(path.name))
        if not shanks:
            shanks = {int(value) for value in re.findall(
                r"(?<![a-z0-9])shank[ _-]*([0-9]+)(?![a-z0-9])", part, re.I
            )}
        if probe and shanks:
            break

    # Use already-open companion data. Rendering labels must never initiate waveform or RF I/O.
    if geometry is not None:
        probe = probe or _probe_name(geometry.probe_name)
        if not shanks:
            shanks = {channel.shank_id for channel in geometry.channels}
    waveform = data._waveform_store
    if waveform is not None:
        session = waveform.manifest.get("session")
        if not probe and isinstance(session, dict):
            probe = _probe_name(session.get("probe"))
        if not shanks:
            shanks = {channel.shank_id for channel in waveform.channels}
    file_labels = None
    if "rfmapFileLabels" in metadata:
        labels = metadata["rfmapFileLabels"]
        # Keep an occupied, malformed field distinct from an absent one so an editor cannot shadow it.
        file_labels = tuple(labels) if isinstance(labels, (tuple, list)) and all(
            isinstance(value, str) for value in labels) else ()
    return AddonDocument(
        path=path, probe_name=probe or probe_name_for_json(path), shank_ids=tuple(sorted(shanks)),
        file_labels=file_labels, source_identity=data.source_identity,
        selected_unit_id=selected_unit_id, tuning_path=tuning_path,
        probe_positions_path=geometry.positions_path if geometry is not None else None,
        probe_channels_path=geometry.channels_path if geometry is not None else None,
        waveform_manifest_path=waveform.manifest_path if waveform is not None else None,
    )
