import os

import pytest

from streetkit.core.workers import MAX_WORKERS, workers


def _cpus():
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def test_a_small_job_stays_in_the_parent():
    assert workers(32, {}) == 1
    assert workers(1, {"STREETKIT_WORKERS": "8"}) == 1


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_a_big_job_uses_the_usable_cpus_up_to_the_limit():
    assert workers(1000, {}) == min(_cpus(), MAX_WORKERS)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_streetkit_workers_caps_it():
    assert workers(1000, {"STREETKIT_WORKERS": "1"}) == 1
    assert workers(1000, {"STREETKIT_WORKERS": " 2 "}) == min(2, _cpus())
    assert workers(1000, {"STREETKIT_WORKERS": "100000"}) == _cpus()     # never more than the CPUs
    assert workers(1000, {"STREETKIT_WORKERS": ""}) == min(_cpus(), MAX_WORKERS)


@pytest.mark.parametrize("bad", ["0", "-3", "four", "2.5"])
@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_a_bad_value_is_an_error_that_names_the_variable(bad):
    with pytest.raises(ValueError, match="STREETKIT_WORKERS"):
        workers(1000, {"STREETKIT_WORKERS": bad})
