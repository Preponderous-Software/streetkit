"""Roofs reconstructed from lidar points instead of a height raster: planes found in the points, cut into faces
over the footprint, with vertical steps where neighbouring faces differ in height. See docs/ROOFS.md."""

from .fit import reconstruct_roof
from .model import RoofModel
from .plane import Plane
from .score import Score

__all__ = ["reconstruct_roof", "RoofModel", "Plane", "Score"]
