from pathlib import Path
import sys

import numpy as np
import pytest

from rfmapping_viewer.companions import discover_probe_geometry_paths, load_probe_geometry
from rfmapping_viewer.waveform import WaveformArtifactStore

# Exercise the release payload without installing it in the test user's profile.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "addons"))
from companions.generate import generate
sys.path.pop(0)


def test_generate_and_open_both_companions(tmp_path):
    source = tmp_path / "sorting"
    source.mkdir()
    np.save(source / "channel_map.npy", [2, 0])
    np.save(source / "channel_positions.npy", [[100, 40], [0, 20]])
    np.save(source / "channel_shanks.npy", np.array([1, 0], dtype=np.float32))
    np.save(source / "spike_clusters.npy", [17, 4, 17, 17, 17])
    np.save(source / "spike_times.npy", [20, 30, 40, 60, 0])
    np.save(source / "spike_positions.npy", [[100, 40], [0, 20], [101, 42], [0, 20], [102, 38]])
    (source / "cluster_group.tsv").write_text("cluster_id\tgroup\n17\tgood\n4\tnoise\n")
    raw = np.zeros((100, 4), dtype="<i2")
    raw[[20, 40, 60], 2] = -80
    raw.tofile(tmp_path / "raw.dat")
    args = dict(raw_file=tmp_path / "raw.dat", raw_channels=4, gain=0.25, sample_rate=10_000)
    pos, wave = generate(source, tmp_path, "ProbeB", **args)
    geometry = load_probe_geometry(pos / "positions.probe")
    assert [(u.unit_id, u.x_um, u.y_um) for u in geometry.units] == [(17, 101, 40)]
    store = WaveformArtifactStore.open(wave)
    summary = store.summary_for(17)
    assert (summary.selected_spike_count, summary.total_spike_count, summary.best_channel_id) == (3, 4, 2)
    assert store.load_unit_template(17).template_uv[5].tolist() == [-20.0, 0.0]
    np.testing.assert_array_equal(store.channel_ids, [2, 0])
    with pytest.raises(FileExistsError):
        generate(source, tmp_path, "ProbeB", **args)
    with pytest.raises(ValueError, match="full channel count"):
        generate(source, tmp_path, "ProbeA", **(args | {"raw_channels": 2}))
    assert not (pos.parent / "ProbeA").exists()
    assert not (wave.parent / "ProbeA").exists()

    (source / "spike_times.npy").unlink()
    (source / "channel_shanks.npy").unlink()
    [pos_only] = generate(source, tmp_path, "ProbeA", waveforms=False, good_only=False, single_shank=True)
    assert [u.unit_id for u in load_probe_geometry(pos_only / "positions.probe").units] == [4, 17]
    assert discover_probe_geometry_paths(tmp_path / "session_A.rfmap", data_root=tmp_path) == (
        "ProbeA", pos_only / "positions.probe", pos_only / "channels.csv"
    )
