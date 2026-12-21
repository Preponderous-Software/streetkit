"""Old import path of core/mesh.py, kept for projects that import streetkit.mesh."""

import sys

from .core import mesh

sys.modules[__name__] = mesh
