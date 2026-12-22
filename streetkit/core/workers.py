"""How many forked workers a build uses. A whole-city build holds a few hundred MB per worker on top of what the parent
parsed, so on a shared or small machine the default of one per CPU (at most 16) can run out of memory. The
STREETKIT_WORKERS environment variable caps it; the CPUs this process may run on (taskset, a container's cpuset) do too."""

from __future__ import annotations

import os

MAX_WORKERS = 16
SMALL_JOB = 32        # this many items or fewer are done in the parent: forking costs more than it saves


def workers(items: int, environ: dict | None = None) -> int:
    """The number of worker processes for `items` jobs: 1 for a small job or where there is no fork, else one per usable
    CPU up to MAX_WORKERS, lowered by STREETKIT_WORKERS when it is set to a positive whole number."""
    if items <= SMALL_JOB or not hasattr(os, "fork"):
        return 1
    try:
        cpus = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cpus = os.cpu_count() or 1
    count = min(cpus, MAX_WORKERS)
    cap = (os.environ if environ is None else environ).get("STREETKIT_WORKERS", "").strip()
    if cap:
        try:
            wanted = int(cap)
        except ValueError:
            raise ValueError(f"STREETKIT_WORKERS is a whole number of workers, not {cap!r}") from None
        if wanted < 1:
            raise ValueError(f"STREETKIT_WORKERS is at least 1, not {wanted}")
        count = min(wanted, cpus)        # an explicit cap may go past MAX_WORKERS, never past the CPUs
    return max(count, 1)
