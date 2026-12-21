"""Old import path of core/buildings.py, kept for projects that import streetkit.buildings."""

import sys

from .core import buildings

sys.modules[__name__] = buildings
