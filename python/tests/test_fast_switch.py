"""Fast Switch pairs only corresponding open views of ON and OFF stimuli."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from addon_test_support import install_test_tools
from rfmapping_viewer.workspace_events import WorkspaceEvent, WorkspaceEventKind as EventKind


@pytest.fixture
def comparison(tmp_path):
    module = install_test_tools(tmp_path, "fast_switch").module("fast_switch")
    host = Mock()
    return module.activate_workspace(host)


def document(path, lum=None, unit=42, visible=(42, 81)):
    doc = Mock()
    doc.path = Path(path)
    doc.metadata_value.side_effect = {"lum": lum}.get
    doc.selected_unit_id = unit
    doc.can_select_unit.side_effect = visible.__contains__
    doc.select_visible_unit.side_effect = visible.__contains__
    return doc


def group(*docs):
    for doc in docs:
        doc.group_documents.return_value = docs


@pytest.mark.parametrize(("left", "right"), [
    ("regular/regular_260729_2.rfmap", "regular/regular_260729_2.rfmap"),
    ("regular_unitsSpikeCounts_260729_2.json", "regular_unitsSpikeCounts_260729_2_off.rfmap"),
    ("rotation_30_unitsSpikeCounts_260729_2.rfmap", "rotation_30/rotation_30_260729_2.rfmap"),
    ("regular_unitsSpikeCounts_260729_2_vertical_bar_pooled_bin3deg.rfmap", "bar_3deg/bar_3deg_260729_2.rfmap"),
    ("regular_unitsSpikeCounts_260729_2free_moving.rfmap", "free_moving/free_moving_260729_2.rfmap"),
])
def test_export_layouts_switch_to_opposite_stimulus_at_same_cluster(comparison, left, right):
    base = "session/data/{root}/good/-100_400_1ms/ProbeA/"
    on = document(base.format(root="rfmapping") + left, unit=81)
    off = document(base.format(root="rfmapping_off") + right)
    group(on, off)
    assert comparison.toolbar_action(on) == ("Switch to OFF", True, "")
    comparison.host.active_workspace_document.return_value = on
    comparison.open_tool()
    off.select_visible_unit.assert_called_once_with(81)
    off.activate.assert_called_once_with()
    assert comparison.toolbar_action(off) == ("Switch to ON", True, "")


def test_named_pairs_share_group_with_other_pairs_and_copies_stay_independent(comparison):
    on = document("probeA/regular_ON_3deg.rfmap", 1)
    off = document("probeA/regular_OFF_3deg.rfmap", 0)
    rot_on = document("probeA/rotation_ON_3deg.rfmap", 1)
    rot_off = document("probeA/rotation_OFF_3deg.rfmap", 0)
    other = document(off.path, 0)
    group(on, rot_off, off, rot_on)
    group(other)
    assert comparison.toolbar_action(other) == ("Switch to ON", False, "")
    comparison.host.active_workspace_document.return_value = rot_on
    comparison.open_tool()
    rot_off.activate.assert_called_once_with()
    off.activate.assert_not_called()
    other.activate.assert_not_called()
    group(on, off, other)
    label, enabled, detail = comparison.toolbar_action(on)
    assert label == "Switch to OFF" and not enabled and "Multiple" in detail
    assert not comparison.toolbar_action(other)[1]
    group(on, off)
    assert comparison.toolbar_action(on)[1]


@pytest.mark.parametrize("changed", ["ProbeA", "good", "-100_400_1ms", "260729_2", "rotation_30", "data/rfmapping"])
def test_never_matches_different_scientific_sources(comparison, changed):
    name = "260729_2/data/rfmapping/good/-100_400_1ms/ProbeA/rotation_30/rotation_30_260729_2"
    on = document(name + ".rfmap", 1)
    right = name.replace(changed, changed + "_other").replace("data/rfmapping/", "data/rfmapping_off/")
    off = document(right + ".rfmap", 0)
    group(on, off)
    assert comparison.toolbar_action(on) == ("Switch to OFF", False, "")


@pytest.mark.parametrize(("name", "lum"), [
    ("regular_GRAY.json", None), ("regular_ON.rfmap", 0.5), ("regular_OFF.rfmap", 1),
    ("rfmapping_off/regular_ON.rfmap", None), ("regular_ONLY.rfmap", None),
    ("unclassified.rfmap", None),
])
def test_unknown_gray_and_conflicting_signals_do_not_expose_a_switch(comparison, name, lum):
    doc = document(name, lum)
    group(doc)
    assert comparison.toolbar_action(doc) is None


def test_missing_cluster_prevents_silent_comparison_and_reload_updates_identity(comparison):
    on = document("example_ON.json", 1, unit=81)
    off = document("example_OFF.json", 0, visible=(42,))
    group(on, off)
    assert comparison.toolbar_action(on) == ("Switch to OFF", False, "Cluster 81 is unavailable in the OFF map.")
    on.selected_unit_id = 42
    assert comparison.toolbar_action(on)[1]
    off.metadata_value.side_effect = {"lum": .5}.get
    comparison.on_workspace_event(WorkspaceEvent(EventKind.READY, off))
    assert not comparison.toolbar_action(on)[1]
    comparison.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, off))
    assert off not in comparison.identities


@pytest.mark.parametrize(("fields", "other_fields", "reason"), [
    ({"probe": "Probe A"}, {"probe": "B"}, "probes"),
    ({"shankId": 0}, {"shankNumber": 1}, "shanks"),
])
def test_renamed_files_respect_embedded_probe_and_shank(comparison, fields, other_fields, reason):
    on = document("map_ON.json")
    off = document("map_OFF.json")
    on.metadata_value.side_effect = fields.get
    off.metadata_value.side_effect = other_fields.get
    group(on, off)
    button = comparison.toolbar_action(on)
    assert not button[1] and reason in button[2]
    off.metadata_value.side_effect = fields.get
    comparison.on_workspace_event(WorkspaceEvent(EventKind.READY, off))
    assert comparison.toolbar_action(on)[1]
