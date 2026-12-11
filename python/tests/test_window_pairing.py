import unittest
import tempfile
from pathlib import Path
from dataclasses import replace
from types import MethodType, SimpleNamespace
from unittest import mock

import rfmapping_gui as gui
import rfmapping_viewer.constants as constants_module
import rfmapping_viewer.display as display_module
import rfmapping_viewer.viewer_state as viewer_state_module
from addon_test_support import install_test_tools
from rfmapping_viewer.workspace_events import WorkspaceEvent, WorkspaceEventKind as EventKind
from gui_test_support import Variable, tk_test_root, unit_data, viewer_stub


class WindowPairingTests(unittest.TestCase):

    @staticmethod
    def bind(viewer, *method_names: str) -> None:
        for method_name in method_names:
            setattr(
                viewer,
                method_name,
                MethodType(getattr(gui.RFMViewer, method_name), viewer),
            )

    @classmethod
    def setUpClass(cls):
        profile = tempfile.TemporaryDirectory()
        cls.addClassCleanup(profile.cleanup)
        store = install_test_tools(Path(profile.name), "window_sync")
        cls.extension = store.load_module(store.installed()["window_sync"])

    def setUp(self):
        self.documents = []
        self.next_group = 1
        self.host = SimpleNamespace(workspace_documents=lambda: self.documents,
                                    active_workspace_document=lambda: None,
                                    set_document_group=self.set_group, leave_document_group=self.leave_group,
                                    refresh_workspace_controls=mock.Mock())
        self.sync = self.extension.activate_workspace(self.host)

    def set_group(self, owner, selected):
        key = owner.tab_group
        if key is None:
            key = mock.Mock()
            key.name = f"Group {self.next_group}"
            self.next_group += 1
        for doc in self.documents:
            if doc is owner or doc in selected:
                doc.tab_group = key
            elif doc.tab_group is key:
                doc.tab_group = None
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.GROUPS_CHANGED, None))

    def leave_group(self, doc):
        doc.tab_group = None
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.GROUPS_CHANGED, None))

    def document(self, units, state=None):
        doc = mock.Mock(tab_group=None, unit_ids=tuple(units), visible_unit_ids=tuple(units),
                        grid_axes=((0.0,), (0.0,)))
        doc.state = state or self.state(unit_id=units[0])
        doc.capture.side_effect = lambda: doc.state

        def apply(incoming, fields=None):
            doc.state = incoming if fields is None else doc.state.merging(incoming, fields)

        doc.apply.side_effect = apply
        self.documents.append(doc)
        return doc

    @staticmethod
    def state(**overrides) -> viewer_state_module.ViewerSyncState:
        values = {
            "unit_id": 20,
            "value_mode": constants_module.VALUE_MODE_COUNT,
            "timeline_bin_center_ms": 50.0,
            "timeline_selection_start_ms": 20.0,
            "timeline_selection_end_ms": 80.0,
            "timeline_anchor_center_ms": 80.0,
            "rf_start_ms": 0.0,
            "rf_end_ms": 20.0,
            "time_resolution_ms": 10.0,
            "x_bins": 6,
            "y_bins": 5,
            "smooth_radius": 1,
            "flip_y": False,
            "palette": "Gray",
            "polar_radius": constants_module.POLAR_RADIUS_MODES[1],
            "polar_layout": False,
            "rgb_mode": False,
            "selected_cell_y_midpoint": 4.0,
            "selected_cell_x_midpoint": 5.0,
            "timeline_scroll_fraction": 0.25,
            "selected_tab": "timeline",
        }
        values.update(overrides)
        return viewer_state_module.ViewerSyncState(**values)

    def test_pairing_status_warns_but_allows_different_unit_lists(self):
        first = self.document([10, 20])
        self.assertEqual(self.sync.toolbar_action(first), ("Sync…", False, ""))
        second = self.document([20, 10])
        self.assertEqual(self.sync.toolbar_action(first), ("Sync…", True, ""))
        self.sync.set_partners(first, [second])
        self.assertEqual(self.sync.toolbar_action(second)[0], "Sync · Group 1…")
        self.assertIn("Unit lists differ", self.sync.toolbar_action(first)[2])
        second.grid_axes = ((20.0,), (0.0,))
        self.assertIn("Cell selection uses source indices", self.sync.toolbar_action(second)[2])

    def test_paired_navigation_uses_sorted_union_and_marks_missing_unit(self):
        doc = self.document([1, 3, 5, 7])
        self.sync.set_partners(doc, [self.document([1, 3, 5, 6, 7]), self.document([2, 3, 5, 7])])
        main = viewer_stub(data=unit_data(doc.unit_ids), unit_idx=Variable(0), _selected_unit_id=1,
                           _last_supported_unit_id=1, _update_all=mock.Mock(),
                           _sync_unit_combo=mock.Mock(), _publish_pairing_state_if_changed=mock.Mock(),
                           _workspace_unit_ids=lambda: self.sync.navigation_units(doc))
        self.bind(main, "_unit_navigation_ids", "_filter_navigation_ids", "_local_unit_index", "_selected_unit_id_value",
                  "_set_selected_unit_id")
        self.assertEqual(main._unit_navigation_ids(), [1, 2, 3, 5, 6, 7])
        gui.RFMViewer._step_unit(main, 1)
        self.assertEqual(main._selected_unit_id, 2)
        self.assertEqual(main.unit_idx.get(), -1)
        gui.RFMViewer._step_unit(main, 1)
        self.assertEqual(main._selected_unit_id, 3)
        self.assertEqual(main.unit_idx.get(), 1)

    def test_pairing_state_maps_unit_id_instead_of_local_index(self) -> None:
        incoming = self.state(unit_id=20)
        viewer = viewer_stub(
            _viewer_ready=True,
            _pair_apply_in_progress=False,
            data=unit_data(unit_pool=[30, 20], n_units=2),
            unit_idx=Variable(0),
            _selected_unit_id=30,
            _last_supported_unit_id=30,
            _normalize_control_values=mock.Mock(),
            _timeline_preview_cache_key="cached",
            _timeline_preview_images={1: object()},
            _update_all=mock.Mock(),
            _capture_pairing_state=mock.Mock(return_value=incoming),
        )
        self.bind(
            viewer,
            "_local_unit_index",
            "_selected_unit_id_value",
            "_set_selected_unit_id",
        )

        gui.RFMViewer._apply_pairing_state(viewer, incoming, frozenset({"unit"}))
        self.assertEqual(viewer._selected_unit_id, 20)
        self.assertEqual(viewer.unit_idx.get(), 1)

        missing = replace(incoming, unit_id=99)
        viewer._capture_pairing_state.return_value = missing
        gui.RFMViewer._apply_pairing_state(viewer, missing, frozenset({"unit"}))
        self.assertEqual(viewer._selected_unit_id, 99)
        self.assertEqual(viewer.unit_idx.get(), -1)

    def test_removed_only_selected_unit_advances_to_next_union_id(self):
        first = self.document([1, 3], self.state(unit_id=2))
        removed = self.document([2, 3])
        third = self.document([3, 5])
        self.sync.set_partners(first, [removed, third])
        third.apply.reset_mock()
        self.documents.remove(removed)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, removed))
        normalized = self.sync.group_for(first).state
        self.assertEqual(normalized.unit_id, 3)
        first.apply.assert_called_once_with(normalized, frozenset({"unit"}))
        third.apply.assert_called_once_with(normalized, frozenset({"unit"}))
        removed.restore_selection.assert_not_called()

    def test_reloaded_window_receives_full_state_when_unit_is_normalized(self):
        canonical = self.state(unit_id=2, palette="Inferno", rf_end_ms=200.0)
        first = self.document([1, 3], canonical)
        reloaded = self.document([2, 3])
        self.sync.set_partners(first, [reloaded])
        reloaded.apply.reset_mock()
        reloaded.visible_unit_ids = reloaded.unit_ids = (3, 5)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.READY, reloaded))
        normalized = replace(canonical, unit_id=3)
        self.assertEqual(self.sync.group_for(first).state, normalized)
        first.apply.assert_called_once_with(normalized, frozenset({"unit"}))
        reloaded.apply.assert_called_once_with(normalized)

    def test_leaving_pairing_restores_last_supported_local_unit(self) -> None:
        viewer = viewer_stub(
            _viewer_ready=False,
            data=unit_data(unit_pool=[1, 3], n_units=2),
            unit_idx=Variable(-1),
            _selected_unit_id=2,
            _last_supported_unit_id=1,
        )
        self.bind(
            viewer,
            "_local_unit_index",
            "_selected_unit_id_value",
            "_selected_local_unit_index",
            "_set_selected_unit_id",
        )

        gui.RFMViewer._restore_local_unit_selection(viewer)

        self.assertEqual(viewer._selected_unit_id, 1)
        self.assertEqual(viewer.unit_idx.get(), 0)

    def test_group_uses_source_and_new_documents_stay_out_until_selected(self):
        state = self.state()
        source = self.document([10, 20], state)
        target = self.document([10, 20])
        outsider = self.document([99])
        self.sync.set_partners(source, [target])
        group = self.sync.group_for(source)
        self.assertIs(group, self.sync.group_for(target))
        self.assertEqual(group.state, state)
        target.apply.assert_called_once_with(state)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.READY, outsider))
        outsider.apply.assert_not_called()
        self.assertIsNone(self.sync.group_for(outsider))
        self.sync.set_partners(source, [target, outsider])
        outsider.apply.assert_called_once_with(state)
        self.assertIs(self.sync.group_for(outsider), group)

    def test_picker_drops_closed_documents_and_preserves_surviving_selection(self):
        owner, first, second, third = [self.document([7]) for _ in range(4)]
        parent = gui.tk.Toplevel(tk_test_root())
        self.addCleanup(parent.destroy)
        self.host.root = parent
        self.host.active_workspace_document = lambda: owner
        for index, doc in enumerate(self.documents):
            doc.parent = parent
            doc.path = Path(f"/fixture/{index}.json")
            doc.labels = ()
        picker = self.sync.open_tool()
        picker.tree.selection_set([item for item, doc in picker.documents.items() if doc in (first, second)])
        self.documents.remove(first)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, first))
        self.assertEqual([picker.documents[item] for item in picker.tree.selection()], [second])
        self.assertNotIn(first, picker.documents.values())
        self.assertFalse(picker.apply_button.instate(["disabled"]))
        self.documents.remove(second)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, second))
        self.assertEqual(tuple(picker.documents.values()), (third,))
        self.assertTrue(picker.apply_button.instate(["disabled"]))
        self.documents.remove(third)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, third))
        self.assertIsNone(self.sync.picker)
        self.assertFalse(picker.winfo_exists())

    def test_group_survives_three_to_two_closure_but_not_two_to_one(self):
        first, second, third = (self.document([10, 20]) for _ in range(3))
        self.sync.set_partners(first, [second, third])
        self.documents.remove(third)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, third))
        self.assertIsNotNone(self.sync.group_for(first))
        self.documents.remove(second)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CLOSED, second))
        self.assertIsNone(self.sync.group_for(first))
        first.restore_selection.assert_called_once()

    def test_regrouping_preserves_other_groups_and_restores_released_members(self):
        a, b, c, d, e, f = [self.document([10, 20]) for _ in range(6)]
        a.state = self.state(palette="Inferno")
        d.state = self.state(palette="Viridis")
        self.sync.set_partners(a, [b, c])
        self.sync.set_partners(d, [e, f])
        a.state = replace(a.state, palette="Gray")
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, a))
        b.apply.assert_called_with(a.state, frozenset({"palette"}))
        e.apply.assert_called_once_with(d.state)
        self.sync.set_partners(a, [b, e])
        e.apply.assert_called_with(a.state)
        self.assertIsNone(self.sync.group_for(c))
        c.restore_selection.assert_called_once()
        self.assertIs(self.sync.group_for(f), self.sync.group_for(d))
        self.assertEqual(self.sync.group_for(d).state, d.state)
        self.sync.leave(d)
        self.assertIsNone(self.sync.group_for(f))
        self.assertIs(self.sync.group_for(a), self.sync.group_for(e))
        self.sync.close()
        self.assertIsNone(self.sync.group_for(a))
        a.restore_selection.assert_called_once()
        b.restore_selection.assert_called_once()
        e.restore_selection.assert_called_once()
        b.apply.reset_mock()
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, a))
        b.apply.assert_not_called()

    def test_clamped_peer_palette_change_preserves_shared_ranges(self):
        state = self.state()
        source = self.document([10, 20], state)
        peer = self.document([10, 20])
        clamped = replace(state, timeline_bin_center_ms=10.0, timeline_selection_start_ms=0.0,
                          rf_start_ms=-10.0, selected_cell_y_midpoint=1.0)
        peer.apply.side_effect = lambda incoming: setattr(peer, "state", clamped)
        self.sync.set_partners(source, [peer])
        peer.state = replace(clamped, palette="Inferno")
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, peer))
        self.assertEqual(self.sync.group_for(peer).state, replace(state, palette="Inferno"))
        source.apply.assert_called_once_with(peer.state, frozenset({"palette"}))

    def test_scroll_only_change_does_not_recapture_target(self):
        source, target = self.document([10, 20]), self.document([10, 20])
        self.sync.set_partners(source, [target])
        target.capture.reset_mock()
        source.state = replace(source.state, timeline_scroll_fraction=0.7)
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, source))
        target.apply.assert_called_with(source.state, frozenset({"timeline_scroll"}))
        target.capture.assert_not_called()
        self.assertEqual(self.sync.group_for(target).baselines[target].timeline_scroll_fraction, 0.7)

    def test_group_broadcast_guard_prevents_feedback_loop(self):
        source, target = self.document([10, 20]), self.document([10, 20])
        self.sync.set_partners(source, [target])
        target.apply.side_effect = lambda state, fields: self.sync.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, target))
        source.state = replace(source.state, palette="Viridis")
        self.sync.on_workspace_event(WorkspaceEvent(EventKind.CHANGED, source))
        source.apply.assert_not_called()

    def test_direct_scroll_apply_never_redraws(self) -> None:
        canvas = mock.Mock()
        canvas.yview.return_value = (0.55, 1.0)
        viewer = viewer_stub(
            _viewer_ready=True,
            _pair_apply_in_progress=False,
            _timeline_scroll_fraction=0.1,
            _restoring_timeline_scroll=False,
            canvases={"timeline": canvas},
            _capture_pairing_state=mock.Mock(),
            _update_all=mock.Mock(),
        )

        gui.RFMViewer._apply_pairing_scroll_fraction(viewer, 0.6)

        canvas.yview_moveto.assert_called_once_with(0.33)
        viewer._update_all.assert_not_called()
        viewer._capture_pairing_state.assert_not_called()
        self.assertEqual(viewer._timeline_scroll_fraction, 0.6)

    def test_exact_bottom_timeline_scroll_is_remembered(self) -> None:
        canvas = mock.Mock()
        canvas.yview.return_value = (0.72, 1.0)
        viewer = SimpleNamespace(
            _restoring_timeline_scroll=False,
            _timeline_scroll_fraction=0.1,
            canvases={"timeline": canvas},
        )

        gui.RFMViewer._timeline_scroll_set(viewer, "0.72", "1.0")
        self.assertEqual(viewer._timeline_scroll_fraction, 1.0)

        viewer._timeline_scroll_fraction = 0.1
        gui.RFMViewer._remember_timeline_scroll(viewer)
        self.assertEqual(viewer._timeline_scroll_fraction, 1.0)

    def test_scroll_progress_is_independent_of_viewport_span(self) -> None:
        self.assertEqual(display_module.timeline_scroll_progress(0.375, 0.625), 0.5)

        short_viewport = mock.Mock()
        short_viewport.yview.return_value = (0.0, 0.2)
        tall_viewport = mock.Mock()
        tall_viewport.yview.return_value = (0.0, 0.5)
        short_viewer = SimpleNamespace(
            canvases={"timeline": short_viewport},
            _timeline_scroll_fraction=0.5,
            _restoring_timeline_scroll=False,
        )
        tall_viewer = SimpleNamespace(
            canvases={"timeline": tall_viewport},
            _timeline_scroll_fraction=0.5,
            _restoring_timeline_scroll=False,
        )

        gui.RFMViewer._restore_timeline_scroll(short_viewer)
        gui.RFMViewer._restore_timeline_scroll(tall_viewer)

        short_viewport.yview_moveto.assert_called_once_with(0.4)
        tall_viewport.yview_moveto.assert_called_once_with(0.25)

    def test_unscrollable_timeline_preserves_desired_progress(self) -> None:
        canvas = mock.Mock()
        canvas.yview.return_value = (0.0, 1.0)
        viewer = SimpleNamespace(
            _restoring_timeline_scroll=False,
            _timeline_scroll_fraction=0.65,
            canvases={"timeline": canvas},
        )

        gui.RFMViewer._timeline_scroll_set(viewer, "0.0", "1.0")
        gui.RFMViewer._remember_timeline_scroll(viewer)
        gui.RFMViewer._restore_timeline_scroll(viewer)

        self.assertEqual(viewer._timeline_scroll_fraction, 0.65)
        canvas.yview_moveto.assert_not_called()

    def test_physical_time_and_cell_midpoints_map_to_target_groups(self) -> None:
        bounds = [(-40.0, -20.0), (-20.0, 0.0), (0.0, 20.0), (20.0, 40.0)]
        viewer = SimpleNamespace(
            _time_groups=lambda: [(0, 1), (2, 3), (4, 5), (6, 7)],
            _time_group_bounds_ms=lambda index: bounds[index],
        )
        viewer._time_group_index_for_ms = MethodType(
            gui.RFMViewer._time_group_index_for_ms, viewer
        )

        self.assertEqual(gui.RFMViewer._time_group_index_for_ms(viewer, 12.0), 2)
        self.assertEqual(gui.RFMViewer._time_group_index_for_ms(viewer, 100.0), 3)
        self.assertEqual(gui.RFMViewer._time_group_range_for_ms(viewer, -5.0, 25.0), (1, 3))

        viewer._display_y_groups = lambda: [(4, 5), (2, 3), (0, 1)]
        viewer._x_groups = lambda: [(0, 2), (3, 5)]
        viewer._axis_group_for_midpoint = gui.RFMViewer._axis_group_for_midpoint
        self.assertEqual(
            gui.RFMViewer._cell_for_pairing_midpoint(viewer, 2.6, 4.2),
            (2, 3, 3, 5),
        )
        self.assertEqual(
            gui.RFMViewer._cell_for_pairing_midpoint(viewer, 99.0, -99.0),
            (4, 5, 0, 2),
        )

    def test_partial_apply_changes_only_requested_fields(self) -> None:
        incoming = self.state(palette="Viridis")
        viewer = viewer_stub(
            _viewer_ready=True,
            _pair_apply_in_progress=False,
            palette_var=Variable("Gray"),
            _normalize_control_values=mock.Mock(),
            _timeline_preview_cache_key="cached",
            _timeline_preview_images={1: object()},
            _update_all=mock.Mock(),
            _capture_pairing_state=mock.Mock(return_value=incoming),
        )

        gui.RFMViewer._apply_pairing_state(viewer, incoming, frozenset({"palette"}))

        self.assertEqual(viewer.palette_var.get(), "Viridis")
        viewer._normalize_control_values.assert_called_once_with()
        viewer._update_all.assert_called_once_with()
        self.assertFalse(viewer._pair_apply_in_progress)

    def test_time_resolution_delta_preserves_peer_local_physical_timeline(self) -> None:
        incoming = self.state(time_resolution_ms=20.0)
        time_resolution = Variable("10")
        bin_var = Variable(2)
        range_start = Variable(2)
        range_end = Variable(3)

        def bounds(index: int) -> tuple[float, float]:
            size = float(time_resolution.get())
            return index * size, (index + 1) * size

        viewer = viewer_stub(
            _viewer_ready=True,
            _pair_apply_in_progress=False,
            time_res_ms_var=time_resolution,
            bin_var=bin_var,
            range_start_var=range_start,
            range_end_var=range_end,
            _timeline_range_anchor=3,
            _time_group_center_ms=lambda index: sum(bounds(index)) / 2.0,
            _timeline_selected_time_bounds_ms=lambda: (
                bounds(min(range_start.get(), range_end.get()))[0],
                bounds(max(range_start.get(), range_end.get()))[1],
            ),
            _time_group_index_for_ms=lambda value: max(
                0, min(4, int(float(value) // float(time_resolution.get())))
            ),
            _time_group_range_for_ms=lambda start, end: (
                max(0, min(4, int(float(start) // float(time_resolution.get())))),
                max(
                    0,
                    min(
                        4,
                        int((float(end) - 1e-9) // float(time_resolution.get())),
                    ),
                ),
            ),
            _normalize_control_values=mock.Mock(),
            _timeline_preview_cache_key="cached",
            _timeline_preview_images={1: object()},
            _update_all=mock.Mock(),
            _capture_pairing_state=mock.Mock(return_value=incoming),
        )

        gui.RFMViewer._apply_pairing_state(
            viewer,
            incoming,
            frozenset({"time_resolution"}),
        )

        self.assertEqual(float(time_resolution.get()), 20.0)
        self.assertEqual(bin_var.get(), 1)
        self.assertEqual((range_start.get(), range_end.get()), (1, 1))
        self.assertEqual(viewer._timeline_range_anchor, 1)

    def test_spatial_bin_delta_remaps_peer_local_selected_midpoint(self) -> None:
        incoming = self.state(x_bins=2, y_bins=2)
        viewer = viewer_stub(
            _viewer_ready=True,
            _pair_apply_in_progress=False,
            data=SimpleNamespace(n_x=6, n_y=6),
            x_bins_var=Variable(6),
            y_bins_var=Variable(6),
            selected_cell=(2, 3, 4, 5),
            _normalize_control_values=mock.Mock(),
            _display_y_groups=lambda: display_module.axis_groups_for_target(6, 2),
            _x_groups=lambda: display_module.axis_groups_for_target(6, 2),
            _axis_group_for_midpoint=gui.RFMViewer._axis_group_for_midpoint,
            _timeline_preview_cache_key="cached",
            _timeline_preview_images={1: object()},
            _update_all=mock.Mock(),
            _capture_pairing_state=mock.Mock(return_value=incoming),
        )
        viewer._cell_for_pairing_midpoint = MethodType(
            gui.RFMViewer._cell_for_pairing_midpoint, viewer
        )

        gui.RFMViewer._apply_pairing_state(
            viewer,
            incoming,
            frozenset({"x_bins", "y_bins"}),
        )

        self.assertEqual(viewer.selected_cell, (3, 5, 3, 5))

    def test_control_normalization_keeps_selected_cell_in_current_groups(self) -> None:
        viewer = SimpleNamespace(
            bin_var=Variable(0),
            range_start_var=Variable(0),
            range_end_var=Variable(0),
            range_start_ms_var=Variable("0"),
            range_end_ms_var=Variable("10"),
            subtract_start_ms_var=Variable("0"),
            subtract_end_ms_var=Variable("10"),
            data=SimpleNamespace(time_bin_edges=[0.0, 0.01]),
            _timeline_range_anchor=None,
            selected_cell=(2, 3, 4, 5),
            _time_groups=mock.Mock(return_value=[(0, 0)]),
            _source_bins_for_time_controls=mock.Mock(return_value=(0, 0)),
            _x_target_bins=mock.Mock(return_value=2),
            _y_target_bins=mock.Mock(return_value=2),
            _smooth_radius=mock.Mock(return_value=0),
            _sync_time_control_ranges=mock.Mock(),
            _cell_for_pairing_midpoint=mock.Mock(return_value=(3, 5, 3, 5)),
        )

        gui.RFMViewer._normalize_control_values(viewer)

        viewer._cell_for_pairing_midpoint.assert_called_once_with(2.5, 4.5)
        self.assertEqual(viewer.selected_cell, (3, 5, 3, 5))
