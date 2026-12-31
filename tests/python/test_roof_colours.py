"""Roof colours come from photographs only: where the imagery has none, a roof has no colour."""

import numpy as np

from streetkit.core.roofs import sample

RING = np.array([[2.0, 2.0], [18.0, 2.0], [18.0, 18.0], [2.0, 18.0]])
BOUNDS = (0.0, 0.0, 20.0, 20.0)


def test_a_photographed_roof_has_its_colour():
    assert sample(np.full((40, 40, 3), (120, 90, 80), np.uint8), BOUNDS, RING) == (120, 90, 80)


def test_a_place_without_a_photograph_has_none():
    assert sample(np.zeros((40, 40, 3), np.uint8), BOUNDS, RING) is None


def test_a_photograph_that_ends_on_a_roof_is_read_where_there_is_one():
    image = np.zeros((40, 40, 3), np.uint8)
    image[:, 20:] = (120, 90, 80)
    assert sample(image, BOUNDS, RING) == (120, 90, 80)
