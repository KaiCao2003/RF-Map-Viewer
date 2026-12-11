"""Switch between the ON and OFF stimulus maps in the current document group."""

import re

from rfmapping_viewer.addon_api import WorkspaceEvent, WorkspaceEventKind as EventKind, WorkspaceToolbarAction


_RF_ROOT = re.compile(r"(rfmapping(?:_cw)?)(?:_(on|off|gray))?", re.IGNORECASE)
_STIMULUS = re.compile(r"(?<![a-z0-9])(on|off|gray)(?![a-z0-9])", re.IGNORECASE)
_KIND = r"regular|rotation(?:_30)?|egocentric(?:_30)?|allocentric_pixelbins(?:_30)?|free_moving|bar_\d+(?:\.\d+)?deg"
_FLAT = re.compile(r"(?P<kind>regular|rotation(?:_30)?|egocentric(?:_30)?|allocentric_pixelbins(?:_30)?)_unitsSpikeCounts_(?P<session>\d{6}_\d+)(?P<tail>.*)")
_ORGANIZED = re.compile(rf"(?P<kind>{_KIND})_(?P<session>\d{{6}}_\d+)")
_OPPOSITE = {"ON": "OFF", "OFF": "ON"}


def _recording_key(parts, stem):
    # The exporter has both a flat and a stimulus-directory layout. Each identifies
    # the same recording, map geometry, unit selection, time binning and probe.
    match = _ORGANIZED.fullmatch(stem)
    if match and parts and parts[-1] == match["kind"]:
        return (*parts[:-1], match["kind"], match["session"])
    match = _FLAT.fullmatch(stem)
    if match:
        kind = match["kind"]
        tail = match["tail"]
        if kind == "regular" and tail in ("free_moving", "_free_moving"):
            kind = "free_moving"
        elif kind == "regular" and (bar := re.fullmatch(r"_vertical_bar_pooled_bin(\d+(?:\.\d+)?deg)", tail)):
            kind = "bar_" + bar[1]
        elif tail:
            return (*parts, stem)
        return (*parts, kind, match["session"])
    return (*parts, stem)


def _identity(doc):
    parts = []
    signals = set()
    map_root = False
    for part in doc.path.parent.parts:
        root = _RF_ROOT.fullmatch(part)
        if root:
            map_root = True
            parts.append(root[1].lower())
            if root[2]:
                signals.add(root[2].upper())
        elif part.lower() in ("on", "off", "gray"):
            signals.add(part.upper())
            parts.append(None)
        else:
            parts.append(part)

    stem = doc.path.stem
    for match in _STIMULUS.finditer(stem):
        signals.add(match[1].upper())
    # Preserve the other name components, including probe, shank, and geometry.
    stem = _STIMULUS.sub("", stem).strip("._ -")
    lum = doc.metadata_value("lum")
    if lum is not None:
        if type(lum) not in (int, float) or lum not in (0, 1):
            return None
        signals.add("ON" if lum == 1 else "OFF")
    if not signals and (map_root or _FLAT.fullmatch(stem)):
        # MATLAB uses an unsuffixed name for the standard ON export.
        signals.add("ON")
    if len(signals) != 1:
        return None
    condition = signals.pop()
    if condition not in _OPPOSITE:
        return None

    def identifier(field, fallback, prefix):
        value = doc.metadata_value(field)
        if value is None:
            value = doc.metadata_value(fallback)
        if value is None:
            return None
        text = str(value).casefold()
        return text.removeprefix(prefix).strip(" _-") if text.startswith(prefix) else text

    return (_recording_key(parts, stem), condition,
            identifier("probe", "probeNumber", "probe"),
            identifier("shankId", "shankNumber", "shank"))


class FastSwitch:
    def __init__(self, host):
        self.host = host
        self.identities = {}

    def _identity(self, doc):
        if doc not in self.identities:
            self.identities[doc] = _identity(doc)
        return self.identities[doc]

    def _comparison(self, owner):
        identity = self._identity(owner)
        if identity is None:
            return None, None, ""
        key, condition, probe, shank = identity
        opposite = _OPPOSITE[condition]
        target = None
        for doc in owner.group_documents():
            if doc is owner:
                continue
            candidate = self._identity(doc)
            if candidate is None or candidate[0] != key:
                continue
            if candidate[1] == condition or target is not None:
                return opposite, None, "Multiple views match this ON/OFF pair. Keep one of each in this group."
            target = doc
        if target is None:
            return opposite, None, ""
        _, _, other_probe, other_shank = self._identity(target)
        if probe is not None and other_probe is not None and probe != other_probe:
            return opposite, None, "The ON and OFF files identify different probes."
        if shank is not None and other_shank is not None and shank != other_shank:
            return opposite, None, "The ON and OFF files identify different shanks."
        unit = owner.selected_unit_id
        if unit is None or not owner.can_select_unit(unit):
            return opposite, None, "Select a visible cluster in the current map."
        if not target.can_select_unit(unit):
            return opposite, None, f"Cluster {unit} is unavailable in the {opposite} map."
        return opposite, target, ""

    def toolbar_action(self, doc):
        opposite, target, detail = self._comparison(doc)
        if opposite is None:
            return None
        return WorkspaceToolbarAction(f"Switch to {opposite}", target is not None, detail)

    def open_tool(self):
        owner = self.host.active_workspace_document()
        if owner is not None:
            _, target, detail = self._comparison(owner)
            if target is not None and target.select_visible_unit(owner.selected_unit_id):
                target.activate()
                return
        else:
            detail = ""
        from tkinter import messagebox

        messagebox.showinfo(
            "Fast Switch", detail or "Open matching ON and OFF maps in the same group, or leave both ungrouped in one window.",
            parent=owner.parent if owner else self.host.root,
        )

    def navigation_units(self, doc):
        return None

    def on_workspace_event(self, event: WorkspaceEvent):
        if event.kind in (EventKind.READY, EventKind.CLOSED):
            self.identities.pop(event.document, None)

    def close(self):
        self.identities.clear()


def activate_workspace(host):
    return FastSwitch(host)
