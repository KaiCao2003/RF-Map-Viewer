from pathlib import Path

import numpy as np
import pytest

from rfmapping_viewer.companions import _csv_integer
from rfmapping_viewer.display import _rectangular_group_sums, format_response_value
from rfmapping_viewer.constants import VALUE_MODE_COUNT
from rfmapping_viewer.spatial_geometry import angular_column, edges_from_centers, spatial_axes


@pytest.mark.parametrize("name,metadata,expected", [
    ("regular_261008_1.rfmap", {}, "square"),
    ("bar_3deg_261008_1.rfmap", {}, "bar"),
    ("regular_unitsSpikeCounts_261008_1_vertical_bar_pooled_bin3deg.rfmap", {}, "bar"),
    ("bar_3deg_261008_1.rfmap", {"isVerticalBar": False}, "square"),
    ("regular_261008_10.rfmap", {"isVerticalBar": False, "fullHeightBar": True}, "bar"),
    ("regular_261019_1.rfmap", {"isVerticalBar": False, "fullHeightBar": False}, "square"),
    ("regular_261008_1.rfmap", {"stimulusGeometry": "horizontal_bar_full_width"}, "bar"),
    ("unnamed.rfmap", {"stimulusGeometry": "square"}, "square"),
    ("unnamed.rfmap", {}, None),
])
def test_overlay_stimulus_shape_follows_the_acquisition(name, metadata, expected):
    assert spatial_axes(Path(name), metadata, [0, 1]).overlay_stimulus == expected


@pytest.mark.parametrize("centers,expected", [
    ([0, 90, 180, 270], (-45, 45, 135, 225, 315)),
    ([270, 180, 90, 0], (315, 225, 135, 45, -45)),
    ([-50, -10, 10, 40], (-70, -30, 0, 25, 55)),
    ([270, 0, 90, 180], (225, 315, 405, 495, 585)),
])
def test_grouped_angular_edges_and_picking(centers, expected):
    assert edges_from_centers(centers) == expected
    axes = spatial_axes(Path("regular_241031_2.rfmap"), {}, centers)
    assert axes.grouped_edges([(0, 1), (2, 3)]) == (expected[0], expected[2], expected[-1])
    for index, angle in enumerate(centers):
        assert angular_column(expected, angle) == index


def test_native_screen_columns_cover_one_calibrated_circle():
    axes = spatial_axes(Path("rfmap.json"), {
        "isRotation": True, "isFineResolution": True,
        "screenDeg": 360., "screenWidthPix": 960,
    }, list(range(960)))
    assert axes.span == 360 and axes.x_unit == "px"
    assert axes.angular_edges[0] == -180.1875 and axes.angular_edges[-1] == 179.8125
    assert (axes.angular_edges[480] + axes.angular_edges[481]) / 2 == 0


def test_integral_subtraction_precedes_float_conversion():
    for large in (2**53, 2**64 - 1):
        source = np.array([[large, 1], [0, 2]], dtype=np.uint64)
        np.testing.assert_array_equal(_rectangular_group_sums(source, [(0, 1)], [(1, 1), (0, 0)]), [[3, float(large)]])


def test_probe_ids_and_fractional_counts():
    assert _csv_integer("9007199254740993.0", "unit_id") == 9007199254740993
    assert _csv_integer("-9.007199254740993e15", "unit_id") == -9007199254740993
    assert float(format_response_value(1/3, VALUE_MODE_COUNT)) == pytest.approx(1/3, rel=.0002)
