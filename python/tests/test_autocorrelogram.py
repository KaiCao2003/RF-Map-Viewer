import io

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib.colors import to_rgba
from PIL import Image

from addons.acg.analysis import (
    available_probes, available_unit_ids, compute_autocorrelogram, make_autocorrelogram_figure,
)


def _session(tmp_path, times, clusters, probe="B"):
    session = tmp_path / "m20" / "260922" / "260922_2"
    data = session / "data" / f"probe{probe}"
    kilosort = session / "kilosort" / f"Probe{probe}" / "kilosort_2"
    data.mkdir(parents=True)
    kilosort.mkdir(parents=True)
    np.save(data / "adc_spike_time.npy", np.array(times)[:, None])
    np.save(kilosort / "spike_clusters.npy", np.array(clusters)[:, None])
    return session


def test_unit_picker_reads_sorted_ids_only_from_the_selected_probes_assignments(tmp_path):
    clusters = np.zeros(1_000_003, dtype=np.int16)
    clusters[0], clusters[-2], clusters[-1] = 31, 4, 31
    session = _session(tmp_path, [], clusters)
    (session / "data/probeB/adc_spike_time.npy").unlink()
    _session(tmp_path, [0.1], [99], probe="A")
    assert available_unit_ids(session, "B") == [0, 4, 31]
    assert available_unit_ids(session, "A") == [99]


def test_probe_picker_requires_both_recording_files(tmp_path):
    session = _session(tmp_path, [0.1], [17])
    assert available_probes(session) == ["B"]
    _session(tmp_path, [0.1], [99], probe="A")
    assert available_probes(session) == ["A", "B"]
    (session / "data/probeB/adc_spike_time.npy").unlink()
    (session / "kilosort/ProbeA/kilosort_2/spike_clusters.npy").unlink()
    assert available_probes(session) == []


def test_rates_use_only_distinct_pairs_from_the_requested_unit(tmp_path):
    session = _session(tmp_path, [0.010, 0, 0.002, 0.005, 0.080], [17, 17, 99, 17, 17])
    result = compute_autocorrelogram(session, "B", 17, window_size=0.012)
    expected = np.zeros(25)
    expected[[7, 17]] = 500  # Two pairs at 5 ms / (4 reference spikes × 1 ms).
    expected[[2, 22]] = 250
    assert result.name == 17
    np.testing.assert_allclose(result.index, np.arange(-12, 13) / 1000)
    np.testing.assert_allclose(result, expected)


def test_coincident_and_nearby_distinct_spikes_count_in_both_directions(tmp_path):
    session = _session(tmp_path, [0.1, 0.1, 0.1002], [17, 17, 17])
    result = compute_autocorrelogram(session, "B", 17, window_size=0.001)
    np.testing.assert_allclose(result, [0, 2000, 0])


def test_bin_edge_ties_are_symmetric_and_outer_edge_is_excluded(tmp_path):
    # Use binary-exact timestamps to exercise both boundary decisions.
    session = _session(tmp_path, [0, 0.125, 0.375], [17] * 3)
    result = compute_autocorrelogram(session, "B", 17, bin_size=0.25, window_size=0.25)
    np.testing.assert_allclose(result, [2 / 0.75, 0, 2 / 0.75])


def test_nonintegral_window_includes_full_bins_with_centers_inside_range(tmp_path):
    session = _session(tmp_path, [0, 0.01], [17, 17])
    result = compute_autocorrelogram(session, "B", 17, bin_size=0.002, window_size=0.025)
    np.testing.assert_allclose(result.index, np.arange(-12, 13) * 0.002)
    narrow = compute_autocorrelogram(session, "B", 17, bin_size=0.002, window_size=0.0005)
    assert narrow.index.tolist() == [0.0]


def test_single_spike_has_no_pairs(tmp_path):
    session = _session(tmp_path, [0.1], [17])
    assert not compute_autocorrelogram(session, "B", 17).any()


def test_missing_unit_and_mismatched_arrays(tmp_path):
    session = _session(tmp_path, [0.1], [99])
    with pytest.raises(ValueError, match="Unit 17 has no spikes"):
        compute_autocorrelogram(session, "B", 17)
    np.save(session / "data/probeB/adc_spike_time.npy", [0.1, 0.2])
    with pytest.raises(ValueError, match="different lengths"):
        compute_autocorrelogram(session, "B", 17)


@pytest.mark.parametrize("setting", [
    {"bin_size": 0}, {"window_size": -0.1}, {"bin_size": float("nan")},
    {"window_size": float("inf")},
])
def test_invalid_timing_is_reported_before_reading_data(tmp_path, setting):
    with pytest.raises(ValueError):
        compute_autocorrelogram(tmp_path, "B", 17, **setting)


def test_figure_and_export_keep_opaque_white_background_and_dark_labels(tmp_path):
    session = _session(tmp_path, [0.1, 0.12], [17, 17])
    acg = compute_autocorrelogram(session, "B", 17)
    with mpl.rc_context({
        "figure.facecolor": "black", "axes.facecolor": "black", "axes.labelcolor": "white",
        "text.color": "white", "xtick.color": "white", "ytick.color": "white",
        "savefig.facecolor": "black", "savefig.transparent": True,
    }):
        figure = make_autocorrelogram_figure(acg, session, "B", 0.001, 0.05)
        axis, = figure.axes
        assert axis.get_xlabel() == "Lag (ms)"
        assert axis.get_ylabel() == "Conditional firing rate (Hz)"
        assert axis.get_title() == "m20 · 260922_2 · ProbeB · Unit 17"
        assert axis.get_xlim() == (-50, 50)
        assert figure.get_facecolor() == axis.get_facecolor() == to_rgba("white")
        assert to_rgba(axis.yaxis.label.get_color()) == to_rgba("#25282d")
        png = io.BytesIO()
        figure.savefig(png, format="png")
        png.seek(0)
        with Image.open(png) as image:
            assert image.getpixel((0, 0)) == (255, 255, 255, 255)
            assert image.getchannel("A").getextrema() == (255, 255)
