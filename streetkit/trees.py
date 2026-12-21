"""Old import path of core/trees.py, kept for projects that import streetkit.trees."""

import sys

from .core import trees

sys.modules[__name__] = trees
