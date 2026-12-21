"""Old import path of core/context.py, kept for projects that import streetkit.context."""

import sys

from .core import context

sys.modules[__name__] = context
