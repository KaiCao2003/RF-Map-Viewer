import hashlib
import io
import json
import time
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

from rfmapping_web import release_addons
from rfmapping_web.app import create_app
from rfmapping_web.config import Settings
from test_rfmapping_web import authenticated_client, write_json


def fixture_packages(store):
    root = Path(__file__).resolve().parents[3] / "addons"
    if not root.is_dir():
        pytest.skip("The end-to-end science fixtures use the repository's independently released add-on sources.")
    metadata = json.loads((root / "catalog.json").read_text())
    items, packages = {}, {}
    for key, member in (("ccg", "analysis.py"), ("roi", "roi.json"), ("companions", "generate.py")):
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("__init__.py", "raise RuntimeError('Desktop entrypoint must not run')")
            archive.write(root / key / member, member)
        content = buffer.getvalue()
        info = metadata[key]
        asset = f"{key}-{info['version']}.zip"
        items[key] = release_addons.Addon.parse(dict(info, id=key, asset=asset, sha256=hashlib.sha256(content).hexdigest()))
        packages[asset] = content
    store.catalog_source = lambda: ("addons-v1.0.2", items)
    store.download = lambda url: packages[url.rsplit("/", 1)[1]]


@pytest.fixture
def recording(tmp_path):
    root = tmp_path / "recordings"
    session = root / "m20" / "260922" / "260922_3"
    source = session / "kilosort" / "ProbeA" / "kilosort_3"
    source.mkdir(parents=True)
    adc = session / "data" / "probeA"
    adc.mkdir(parents=True)
    # Two clusters fire every 20 ms, with unit 22 following unit 11 by 3 ms.
    times = np.ravel(np.column_stack((np.arange(12) * .02 + .01, np.arange(12) * .02 + .013)))
    np.save(adc / "adc_spike_time.npy", times)
    np.save(source / "spike_clusters.npy", np.tile([11, 22], 12))
    np.save(source / "spike_times.npy", np.round(times * 30000).astype("int64"))
    np.save(source / "channel_map.npy", [0, 1])
    np.save(source / "channel_positions.npy", [[0, 20], [20, 40]])
    np.save(source / "channel_shanks.npy", [0, 0])
    np.save(source / "spike_positions.npy", np.tile([[0, 20], [20, 40]], (12, 1)))
    (source / "cluster_group.tsv").write_text("cluster_id\tgroup\n11\tgood\n22\tgood\n")
    raw = root / "ap.dat"
    np.arange(16000, dtype="<i2").tofile(raw)
    rf = session / "data" / "rfmapping" / "ProbeA" / "regular.json"
    write_json(rf)
    positions = session / "data" / "spike_position" / "ProbeA" / "positions.probe"
    positions.parent.mkdir(parents=True)
    positions.write_text("unit_index,unit_id,x_um,y_um\n0,11,0,20\n1,22,20,40\n2,99,5,10\n")
    settings = Settings(root, tmp_path/"cache", tmp_path/"exports", gate_db_path=tmp_path/"prefs"/"gate.sqlite")
    app = create_app(settings)
    fixture_packages(app.state.utility_store)
    return app, rf, session, source, raw


def install(client, key):
    response = client.post(f"/api/utilities/{key}/install")
    assert response.status_code in (200, 204), response.text


def test_installed_ccg_and_generator(recording):
    app, _, session, source, raw = recording
    with authenticated_client(app) as client:
        for tool in ("ccg", "companions"):
            install(client, tool)
        bound = "/api/utilities/ccg"
        params = {"session": str(session), "probe": "ProbeA"}
        assert client.get(bound + "/units", params=params).json()["unitIds"] == [11, 22]
        result = client.post(bound + "/compute", json=dict(params, unitIds=[11, 22], binMs=1, windowMs=10))
        assert result.status_code == 200, result.text
        data = result.json()
        assert data["lagsMs"][int(np.argmax(data["pairs"][0]["ratesHz"]))] == pytest.approx(3)
        params = {"source": str(source), "probe": "ProbeA", "rawFile": str(raw), "rawChannels": 2, "gain": .195}
        job = client.post("/api/utilities/companions/jobs", json=params)
        assert job.status_code == 202, job.text
        status_url = "/api/utilities/companions/jobs/" + job.json()["id"]
        until = time.monotonic() + 20
        while True:
            state = client.get(status_url).json()
            if state["status"] not in ("queued", "running") or time.monotonic() > until:
                break
            time.sleep(.02)
        assert state["status"] == "complete", state
        with ZipFile(io.BytesIO(client.get(state["downloadUrl"]).content)) as archive:
            assert "spike_position/ProbeA/positions.probe" in archive.namelist()
            assert json.loads(archive.read("waveform/ProbeA/manifest.json"))["units"]["count"] == 2
        with authenticated_client(app) as other:
            install(other, "companions")
            assert other.get(status_url).status_code == 404
            assert other.get(state["downloadUrl"]).status_code == 404
        assert not (session/"data"/"waveform").exists()


def test_roi_is_remembered_private_and_uses_all_probe_units(recording):
    app, rf, session, _, _ = recording
    with authenticated_client(app) as client:
        opened = client.post("/api/datasets/open", json={"path": str(rf)})
        assert opened.status_code == 200, opened.text
        endpoint = "/api/utilities/roi/" + opened.json()["id"]
        assert client.get(endpoint).status_code == 409
        install(client, "roi")
        assert client.get(endpoint).json()["name"] == "ROI"
        name = "丘脑 anterior"
        saved = client.put(endpoint, json={"name": name, "unitIds": [99]})
        assert saved.status_code == 200, saved.text
        reopened = client.get(endpoint).json()
        assert (reopened["name"], reopened["unitIds"]) == (name, [99])
        assert reopened["filename"] == name + "_unit.npy"
        rows = np.load(io.BytesIO(client.get(reopened["downloadUrl"]).content), allow_pickle=False)
        assert rows.tolist() == [("ProbeA", 99)]
        assert client.put(endpoint, json={"name": "../outside", "unitIds": []}).status_code == 422
        assert client.put(endpoint, json={"name": name, "unitIds": [-999]}).status_code == 422
        with authenticated_client(app) as other:
            install(other, "roi")
            assert other.get(endpoint).json()["name"] == "ROI"
            assert other.get(reopened["downloadUrl"]).status_code == 404
        assert not (session / "data" / reopened["filename"]).exists()


def test_utility_inputs_stay_under_the_recording_root(recording, tmp_path):
    app, _, session, source, raw = recording
    outside = tmp_path / "outside.npy"
    np.save(outside, [11, 22])
    (source / "spike_clusters.npy").unlink()
    (source / "spike_clusters.npy").symlink_to(outside)
    with authenticated_client(app) as client:
        install(client, "ccg")
        install(client, "companions")
        assert client.get("/api/utilities/ccg/units", params={"session":str(session),"probe":"ProbeA"}).status_code == 422
        generated = client.post("/api/utilities/companions/jobs", json={"source":str(source),"probe":"ProbeA","waveforms":False})
        assert generated.status_code == 422
        listed = client.get("/api/fs/list", params={"kind":"ap-binary"}).json()
        assert raw.name in [item["name"] for item in listed["entries"]]


def test_legacy_roi_seeds_both_probes_and_stays_read_only(recording):
    app, rf, session, _, _ = recording
    legacy = session / "data" / "adn_neuron.npy"
    np.save(legacy, np.array([("ProbeA", 22), ("ProbeB", 84)], dtype=[("probe", "U16"), ("unit_id", "i8")]))
    before = legacy.read_bytes()
    with authenticated_client(app) as client:
        install(client, "roi")
        dataset = client.post("/api/datasets/open", json={"path": str(rf)}).json()["id"]
        endpoint = f"/api/utilities/roi/{dataset}"
        initial = client.get(endpoint).json()
        assert (initial["name"], initial["unitIds"]) == ("adn", [22])
        saved = client.put(endpoint, json={"name": "adn", "unitIds": [11]}).json()
        rows = np.load(io.BytesIO(client.get(saved["downloadUrl"]).content), allow_pickle=False)
        assert set(rows.tolist()) == {("ProbeA", 11), ("ProbeB", 84)}
    assert legacy.read_bytes() == before
    assert not legacy.with_name("adn_unit.npy").exists()
