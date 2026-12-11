import tempfile
import unittest
from pathlib import Path

import numpy as np

from rfmapping_viewer.adn_selection import (
    ADN_DTYPE,
    adn_selection_path,
    load_adn_units,
    save_adn_units,
    unit_ids_in_polygon,
)
from rfmapping_viewer.companions import ProbeGeometry, ProbeUnitPosition


def geometry(*units: tuple[int, float | None, float | None]) -> ProbeGeometry:
    return ProbeGeometry(
        "ProbeA", Path("positions.csv"), None, (),
        tuple(ProbeUnitPosition(*unit) for unit in units),
    )


class ADNSelectionTests(unittest.TestCase):
    def test_polygon_uses_physical_positions_and_includes_boundary(self) -> None:
        probe = geometry(
            (42, 5, 5), (8, 0, 5), (100, 10, 10), (17, 10.01, 5),
            (42, 5, 5), (99, -1, 1),
        )
        vertices = [(0, 0), (10, 0), (10, 10), (0, 10)]

        self.assertEqual(unit_ids_in_polygon(probe, vertices), [42, 8, 100])
        self.assertEqual(unit_ids_in_polygon(probe, vertices[::-1]), [42, 8, 100])
        self.assertEqual(unit_ids_in_polygon(probe, vertices + vertices[:1]), [42, 8, 100])

    def test_slanted_boundary_does_not_include_points_beyond_edge(self) -> None:
        probe = geometry((1, 5, 5), (2, 10, 0), (3, 10.01, -0.01), (4, 5, 5.01))

        self.assertEqual(
            unit_ids_in_polygon(probe, [(0, 0), (10, 0), (0, 10)]),
            [1, 2],
        )

    def test_concave_polygon_and_unlocated_units(self) -> None:
        probe = geometry(
            (1, 1, 1), (2, 3, 3), (3, 1, 3), (4, None, None),
            (5, np.nan, np.nan), (6, np.inf, 1),
        )
        vertices = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]

        self.assertEqual(unit_ids_in_polygon(probe, vertices), [1, 3])
        self.assertEqual(unit_ids_in_polygon(geometry(), vertices), [])
        with self.assertRaises(ValueError):
            unit_ids_in_polygon(probe, [(0, 0), (1, 1)])
        with self.assertRaises(ValueError):
            unit_ids_in_polygon(probe, [(0, 0), (1, np.nan), (1, 1)])

    def test_session_path_uses_open_recording(self) -> None:
        source = Path("/recordings/m21/261006_3/data/rfmapping/good/window/ProbeA/regular.rfmap")
        self.assertEqual(
            adn_selection_path(source),
            Path("/recordings/m21/261006_3/data/ROI_unit.npy"),
        )
        self.assertIsNone(adn_selection_path(Path("/exports/regular_261006_3_A.rfmap")))

    def test_save_replaces_current_probe_and_preserves_other_probes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "261006_3" / "data" / "adn_neuron.npy"
            self.assertEqual(load_adn_units(path, "ProbeA"), set())
            save_adn_units(path, "ProbeA", [42, 17, 42])
            save_adn_units(path, "ProbeB", [42, 8])
            save_adn_units(path, "ProbeA", [99, 17])

            self.assertEqual(load_adn_units(path, "ProbeA"), {17, 99})
            self.assertEqual(load_adn_units(path, "ProbeB"), {8, 42})
            rows = np.load(path, allow_pickle=False)
            self.assertEqual(rows.dtype, ADN_DTYPE)
            self.assertEqual(rows[rows["probe"] == "ProbeA"]["unit_id"].tolist(), [17, 99])
            save_adn_units(path, "ProbeA", [])
            self.assertEqual(load_adn_units(path, "ProbeA"), set())
            self.assertEqual(load_adn_units(path, "ProbeB"), {8, 42})
            save_adn_units(path, "ProbeB", [])
            self.assertEqual(np.load(path, allow_pickle=False).shape, (0,))

    def test_wrong_file_schema_is_rejected_without_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "adn_neuron.npy"
            np.save(path, np.asarray([17, 42]), allow_pickle=False)
            before = path.read_bytes()

            with self.assertRaises(ValueError):
                load_adn_units(path, "ProbeA")
            with self.assertRaises(ValueError):
                save_adn_units(path, "ProbeA", [99])
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()


def test_named_roi_imports_legacy_adn_for_all_probes_and_preserves_source(tmp_path):
    from rfmapping_viewer.adn_selection import remembered_roi, remember_roi, roi_name
    import pytest

    source = tmp_path / "261006_3" / "data" / "regular.rfmap"
    target = adn_selection_path(source, "adn")
    legacy = target.with_name("adn_neuron.npy")
    save_adn_units(legacy, "ProbeA", [9])
    save_adn_units(legacy, "ProbeB", [42])
    assert remembered_roi(source, tmp_path / "pref") == "adn"
    assert load_adn_units(target, "ProbeB") == {42}
    save_adn_units(target, "ProbeA", [4])
    assert load_adn_units(legacy, "ProbeA") == {9}
    assert load_adn_units(target, "ProbeB") == {42}
    assert load_adn_units(adn_selection_path(source, "LM"), "ProbeA") == set()
    remember_roi(tmp_path / "pref", " AV ")
    assert remembered_roi(source, tmp_path / "pref") == "AV"
    for label in ["", "../data", "a/b", "a\\b", "NUL.v1", "end.", "a\x00b"]:
        with pytest.raises(ValueError):
            roi_name(label)


def test_roi_saves_on_different_probes_cannot_overwrite_in_flight_changes(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    import pytest
    from addons.roi import storage

    target = tmp_path / "session" / "ROI_unit.npy"
    entered, resume = Event(), Event()
    write = storage.save_adn_units

    def paused_write(path, probe, units):
        if probe == "ProbeA":
            entered.set()
            assert resume.wait(10)
        write(path, probe, units)

    monkeypatch.setattr(storage, "save_adn_units", paused_write)
    with ThreadPoolExecutor(max_workers=1) as worker:
        first = worker.submit(storage.save_roi_edits, target, "ProbeA", set(), {1})
        try:
            assert entered.wait(10)
            with pytest.raises(ValueError, match="Another editor"):
                storage.save_roi_edits(target, "ProbeB", set(), {2})
        finally:
            resume.set()
        assert first.result() == {1}
    assert storage.save_roi_edits(target, "ProbeB", set(), {2}) == {2}
    assert load_adn_units(target, "ProbeA") == {1}
    assert load_adn_units(target, "ProbeB") == {2}
