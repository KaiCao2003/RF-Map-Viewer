"""All-window sync keeps a common state even when a file clamps a control."""

from dataclasses import replace
from unittest.mock import Mock

from rfmapping_viewer.basic_sync import BasicWindowSync
from rfmapping_viewer.viewer_state import ViewerSyncState


def document(units, *, max_rf=200):
    doc = Mock(unit_ids=units, visible_unit_ids=units, grid_axes=((0,), (0,)))
    doc.state = ViewerSyncState(
        unit_id=units[0], value_mode="Spike count", timeline_bin_center_ms=10,
        timeline_selection_start_ms=0, timeline_selection_end_ms=20, timeline_anchor_center_ms=None,
        rf_start_ms=0, rf_end_ms=max_rf, time_resolution_ms=10, x_bins=1, y_bins=1,
        smooth_radius=0, flip_y=False, palette="Gray", polar_radius="Linear", polar_layout=False,
        rgb_mode=False, selected_cell_y_midpoint=None, selected_cell_x_midpoint=None,
        timeline_scroll_fraction=0.0, selected_tab="rf",
    )
    doc.capture.side_effect = lambda: doc.state

    def apply(state, fields=None):
        updated = state if fields is None else doc.state.merging(state, fields)
        doc.state = replace(updated, rf_end_ms=min(updated.rf_end_ms, max_rf))

    doc.apply.side_effect = apply
    doc.select_unit.side_effect = lambda unit, unavailable=False: setattr(doc, "state", replace(doc.state, unit_id=unit))
    return doc


def test_global_sync_transfers_only_real_user_changes_and_adopts_new_and_reloaded_documents():
    first = document((42, 81))
    clipped = document((42,), max_rf=50)
    docs = [first, clipped]
    sync = BasicWindowSync(lambda: docs)
    assert not sync.enabled
    sync.toggle(first)
    assert sync.enabled and clipped.state.rf_end_ms == 50
    clipped.state = replace(clipped.state, palette="Viridis")
    sync.event("changed", clipped)
    assert (first.state.palette, first.state.rf_end_ms) == ("Viridis", 200)

    late = document((81, 99))
    docs.append(late)
    sync.event("ready", late)
    assert late.state == first.state
    assert sync.navigation_units(late) == [42, 81, 99]

    late.state = replace(late.state, rf_end_ms=25)
    sync.event("ready", late)
    assert late.state.rf_end_ms == 200
    clipped.capture.reset_mock()
    first.state = replace(first.state, timeline_scroll_fraction=0.63)
    sync.event("changed", first)
    assert late.state.timeline_scroll_fraction == clipped.state.timeline_scroll_fraction == 0.63
    clipped.capture.assert_not_called()

    docs.remove(first)
    sync.event("closed", first)
    assert sync.enabled
    docs.remove(clipped)
    sync.event("closed", clipped)
    assert not sync.enabled and sync.navigation_units(late) is None
    late.restore_selection.assert_called_once_with()
    first.restore_selection.assert_not_called()


def test_settings_are_applied_before_choosing_available_cluster_and_empty_union_stays_unavailable():
    first, other = document((7, 8)), document((7, 9))
    sync = BasicWindowSync(lambda: (first, other))
    sync.toggle(first)
    settings = object()
    first.visible_unit_ids = (8,)
    other.apply_settings.side_effect = lambda _: setattr(other, "visible_unit_ids", (9,))
    sync.event("settings", first, settings)
    other.apply_settings.assert_called_once_with(settings)
    assert other.state.unit_id == first.state.unit_id == 8
    first.visible_unit_ids = other.visible_unit_ids = ()
    sync.event("units_changed", None)
    assert sync.navigation_units(first) == []
    other.select_unit.assert_called_with(8, unavailable=True)
    sync.toggle(other)
    assert not sync.enabled
    first.restore_selection.assert_called_once_with()
    other.restore_selection.assert_called_once_with()
