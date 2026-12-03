import io
import json

import numpy as np
import pytest

from addons.acg.analysis import (
    available_unit_ids, compute_autocorrelogram, is_openephys_session, make_autocorrelogram_figure,
)


def write_oe_session(session, rate=20_000, probe="A"):
    recording = session / "Record Node 103" / "experiment1" / "recording1"
    streams = []
    for name, sample_rate in ((f"Probe{probe}", rate), ("OneBox-ADC", 30_300.5)):
        folder = f"OneBox-110.{name}"
        stream = recording / "continuous" / folder
        stream.mkdir(parents=True)
        sample_numbers = np.arange(10_000) + 762_000
        np.save(stream / "sample_numbers.npy", sample_numbers)
        np.save(stream / "timestamps.npy", sample_numbers / sample_rate)
        np.zeros((10_000, 2), dtype=np.int16).tofile(stream / "continuous.dat")
        streams.append({"stream_name": name, "folder_name": folder + "/", "num_channels": 2,
                        "sample_rate": sample_rate})
    (recording / "structure.oebin").write_text(json.dumps({"continuous": streams, "events": [], "spikes": []}))
    return session


def write_sorter(folder, samples, clusters, rate=20_000):
    folder.mkdir(parents=True)
    np.save(folder / "spike_times.npy", np.asarray(samples, dtype=np.int64).reshape(-1, 1))
    np.save(folder / "spike_clusters.npy", np.asarray(clusters, dtype=np.int32).reshape(-1, 1))
    (folder / "params.py").write_text(f"dat_path = 'D:/old/concat.bin'\nsample_rate = {rate}\n")
    return folder


def sources(tmp_path, samples, clusters):
    session = write_oe_session(tmp_path / "acquisition" / "run with spaces")
    sorting = write_sorter(tmp_path / "separate drive" / "curated units", samples, clusters)
    return session, sorting


def test_session_uses_oe_structure_and_rejects_enclosing_analysis_folder(tmp_path):
    outer = tmp_path / "260922_2"
    session = write_oe_session(outer / "freely named acquisition")
    assert is_openephys_session(session)
    assert not is_openephys_session(outer)
    assert not is_openephys_session(tmp_path / "other")
    assert not is_openephys_session(write_sorter(tmp_path / "sort", [14], [3]))


def test_unit_picker_reads_only_the_selected_sorter_assignments(tmp_path):
    clusters = np.zeros(1_000_003, dtype=np.int16)
    clusters[0], clusters[-2], clusters[-1] = 31, 4, 31
    first = tmp_path / "first curation"
    first.mkdir()
    np.save(first / "spike_clusters.npy", clusters)
    other = write_sorter(tmp_path / "second curation", [4], [99])
    assert available_unit_ids(first) == [0, 4, 31]
    assert available_unit_ids(other) == [99]


@pytest.mark.parametrize("params_present", [True, False])
def test_rates_use_selected_sorter_sample_indices_and_neural_rate(tmp_path, params_present):
    session, sorting = sources(tmp_path, [200, 0, 40, 100, 1600], [17, 17, 99, 17, 17])
    if not params_present:
        (sorting / "params.py").unlink()
    result = compute_autocorrelogram(session, sorting, 17, window_size=0.012)
    expected = np.zeros(25)
    expected[[7, 17]] = 500  # Two pairs at 5 ms / (4 reference spikes × 1 ms).
    expected[[2, 22]] = 250
    assert result.name == 17
    np.testing.assert_allclose(result.index, np.arange(-12, 13) / 1000)
    np.testing.assert_allclose(result, expected)


def test_external_sorter_for_two_probes_with_a_common_sample_rate(tmp_path):
    session, sorting = sources(tmp_path, [100, 200], [17, 17])
    descriptor, = session.glob("Record Node */experiment*/recording*/structure.oebin")
    metadata = json.loads(descriptor.read_text())
    second_probe = dict(metadata["continuous"][0], stream_name="ProbeB", folder_name="OneBox-110.ProbeB/")
    metadata["continuous"].append(second_probe)
    descriptor.write_text(json.dumps(metadata))
    stream = descriptor.parent / "continuous" / second_probe["folder_name"]
    stream.mkdir()
    np.save(stream / "sample_numbers.npy", np.arange(9_998))
    curve = compute_autocorrelogram(session, sorting, 17, window_size=.005)
    expected = np.zeros(11)
    expected[[0, 10]] = 500
    np.testing.assert_allclose(curve, expected)


def test_coincident_and_nearby_distinct_spikes_count_in_both_directions(tmp_path):
    session, sorting = sources(tmp_path, [2000, 2000, 2004], [17, 17, 17])
    result = compute_autocorrelogram(session, sorting, 17, window_size=0.001)
    np.testing.assert_allclose(result, [0, 2000, 0])


def test_bin_edge_ties_are_symmetric_and_outer_edge_is_excluded(tmp_path):
    # The sample offsets are 0, 0.125 and 0.375 seconds.
    session, sorting = sources(tmp_path, [0, 2500, 7500], [17] * 3)
    result = compute_autocorrelogram(session, sorting, 17, bin_size=0.25, window_size=0.25)
    np.testing.assert_allclose(result, [2 / 0.75, 0, 2 / 0.75])


def test_nonintegral_window_includes_full_bins_with_centers_inside_range(tmp_path):
    session, sorting = sources(tmp_path, [0, 200], [17, 17])
    result = compute_autocorrelogram(session, sorting, 17, bin_size=0.002, window_size=0.025)
    np.testing.assert_allclose(result.index, np.arange(-12, 13) * 0.002)
    narrow = compute_autocorrelogram(session, sorting, 17, bin_size=0.002, window_size=0.0005)
    assert narrow.index.tolist() == [0.0]


def test_single_spike_has_no_pairs(tmp_path):
    session, sorting = sources(tmp_path, [20], [17])
    assert not compute_autocorrelogram(session, sorting, 17).any()


def test_missing_unit_and_mismatched_arrays(tmp_path):
    session, sorting = sources(tmp_path, [2000], [99])
    with pytest.raises(ValueError, match="Unit 17 has no spikes"):
        compute_autocorrelogram(session, sorting, 17)
    np.save(sorting / "spike_times.npy", [2000, 4000])
    with pytest.raises(ValueError, match="different lengths"):
        compute_autocorrelogram(session, sorting, 17)


@pytest.mark.parametrize("sample", [-1, 10_000])
def test_spike_samples_must_fit_selected_recording(tmp_path, sample):
    session, sorting = sources(tmp_path, [10, sample], [17, 17])
    with pytest.raises(ValueError):
        compute_autocorrelogram(session, sorting, 17)


def test_sorter_rate_must_match_neural_stream_and_params_are_never_executed(tmp_path):
    session, sorting = sources(tmp_path, [50, 75], [17, 17])
    params = sorting / "params.py"
    params.write_text("sample_rate = 30300.5\n")
    with pytest.raises(ValueError):
        compute_autocorrelogram(session, sorting, 17)
    marker = tmp_path / "executed"
    params.write_text(f"sample_rate = open({str(marker)!r}, 'w').write('executed')\n")
    with pytest.raises(ValueError):
        compute_autocorrelogram(session, sorting, 17)
    assert not marker.exists()


@pytest.mark.parametrize("setting", [
    {"bin_size": 0}, {"window_size": -0.1}, {"bin_size": float("nan")},
    {"window_size": float("inf")},
])
def test_invalid_timing_is_reported_before_reading_data(tmp_path, setting):
    with pytest.raises(ValueError):
        compute_autocorrelogram(tmp_path, tmp_path, 17, **setting)


def test_figure_and_export_keep_opaque_white_background_and_dark_labels(tmp_path):
    import matplotlib as mpl
    from matplotlib.colors import to_rgba
    from PIL import Image

    session, sorting = sources(tmp_path, [2000, 2400], [17, 17])
    acg = compute_autocorrelogram(session, sorting, 17)
    with mpl.rc_context({
        "figure.facecolor": "black", "axes.facecolor": "black", "axes.labelcolor": "white",
        "text.color": "white", "xtick.color": "white", "ytick.color": "white",
        "savefig.facecolor": "black", "savefig.transparent": True,
    }):
        figure = make_autocorrelogram_figure(acg, session, sorting, 0.001, 0.05)
        axis, = figure.axes
        assert axis.get_xlabel() == "Lag (ms)"
        assert axis.get_ylabel() == "Conditional firing rate (Hz)"
        assert session.name in axis.get_title()
        assert sorting.name in axis.get_title()
        assert axis.get_title().endswith("Unit 17")
        assert axis.get_xlim() == (-50, 50)
        assert figure.get_facecolor() == axis.get_facecolor() == to_rgba("white")
        assert to_rgba(axis.yaxis.label.get_color()) == to_rgba("#25282d")
        png = io.BytesIO()
        figure.savefig(png, format="png")
        png.seek(0)
        with Image.open(png) as image:
            assert image.getpixel((0, 0)) == (255, 255, 255, 255)
            assert image.getchannel("A").getextrema() == (255, 255)
