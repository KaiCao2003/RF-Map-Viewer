"""Start an isolated viewer with real tool archives and a small Kilosort recording."""
import json
import os
import sys
from pathlib import Path

import numpy as np
from rfmapping_web.app import app
from rfmapping_web.release_addons import Addon

repo = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(repo / "release"))
from build_addons import build_package

inputs = Path(os.environ["RFMAPPING_RF_ROOT"])
session = inputs / "260702_1"
sorting = session / "kilosort/ProbeA/kilosort_1"
sorting.mkdir(parents=True)
times = np.arange(25, 1225, 10)
clusters = np.tile([11, 22, 33], len(times) // 3)
for key, value in {
    "channel_map": [0, 1],
    "channel_positions": [[0, 20], [20, 45]],
    "channel_shanks": [0, 0],
    "spike_times": times,
    "spike_clusters": clusters,
    "spike_positions": [[0, 20] if unit == 11 else [20, 45] for unit in clusters],
}.items():
    np.save(sorting / (key + ".npy"), value)
(sorting / "cluster_group.tsv").write_text("cluster_id\tgroup\n11\tgood\n22\tgood\n33\tgood\n")
adcs = session / "data/probeA"
adcs.mkdir(parents=True)
np.save(adcs / "adc_spike_time.npy", times / 10_000)
raw = np.zeros((1300, 3), dtype="<i2")
raw[times, 0] = -100
raw.tofile(session / "recording.dat")
positions = session / "data/spike_position/ProbeA"
positions.mkdir(parents=True)
(positions / "positions.probe").write_text("unit_index,unit_id,x_um,y_um\n0,11,0,20\n1,22,20,45\n2,33,20,45\n")
rf = session / "data/rfmapping/good/window/ProbeA"
rf.mkdir(parents=True)
unit = [[[1,2,3], [2,3,4]]]
(rf / "utility.json").write_text(json.dumps({
    "unitsSpikeCounts": [unit, unit], "unitsSpikeCountsSize": [2,1,2,3], "unitPool": [11,22],
    "xPositions": [-5,5], "yPositions":[0], "timeBinEdges":[-.1,0,.1,.2],
    "responseUnits":"spike_count", "responseNormalization":"none",
    "spikeCountDefinition":"each_qualifying_trial_contributes_once_per_final_spatial_bin",
    "occupancyTimeSec":[[.2,.4]], "occupancyTimeSecSize":[1,2],
    "occupancyTimeDefinition":"sum_of_qualifying_trial_durations_per_final_spatial_bin",
}))

packages = inputs.parent / "packages"
packages.mkdir()
catalog = json.loads((repo / "addons/catalog.json").read_text())
def release(version):
    return {key: Addon.parse(build_package(repo / "addons", key, {**item, "version": version}, packages))
            for key, item in catalog.items()}
old, new = release("1.0.0"), release("1.1.0")
def catalog_source():
    latest = (inputs.parent / "publish-new").exists()
    return ("addons-v1.1.0", new) if latest else ("addons-v1.0.0", old)
app.state.utility_store.catalog_source = catalog_source
app.state.utility_store.download = lambda url: (packages / url.rsplit("/", 1)[1]).read_bytes()
