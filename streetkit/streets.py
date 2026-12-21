"""Old import path of core/streets.py, kept for projects that import streetkit.streets."""

import sys

from .core import streets

sys.modules[__name__] = streets
