"""
LEVEL 4: Passive Health Tracking (circuit breaker)
==================================================

The HealthTracker watches real request results:
  - After N failures IN A ROW, the backend is marked unhealthy ("tripped").
  - After `recovery_timeout` seconds, refresh() gives it another chance.
  - Probation: right after recovering, ONE failure trips it again.
    One success ends probation.

Tests use a FakeClock so "waiting 30 seconds" is instant.

Run only this level:  pytest test_level4_health_tracker.py -v
"""

import pytest

from challenge import HealthTracker, RoundRobinBalancer
from conftest import FakeClock, is_healthy, make


def setup(threshold=3, timeout=30.0):
    """A balancer with backends a and b, a tracker on top, and a fake clock."""
    lb = make(RoundRobinBalancer(), "ab")
    clock = FakeClock()
    tracker = HealthTracker(lb, failure_threshold=threshold,
                            recovery_timeout=timeout, clock=clock)
    return lb, tracker, clock


def trip(tracker, backend_id, times=3):
    """Record enough failures in a row to trip the backend."""
    for _ in range(times):
        tracker.record_failure(backend_id)


class TestTripping:

    def test_two_failures_are_not_enough(self):
        """Threshold is 3, so 2 failures leave `a` healthy."""
        lb, tracker, _ = setup()
        trip(tracker, "a", times=2)
        assert is_healthy(lb, "a")

    def test_three_failures_in_a_row_trip_the_backend(self):
        """3 failures in a row mark `a` unhealthy; `b` is untouched."""
        lb, tracker, _ = setup()
        trip(tracker, "a")
        assert not is_healthy(lb, "a")
        assert is_healthy(lb, "b")

    def test_a_success_resets_the_failure_streak(self):
        """fail, fail, SUCCESS, fail, fail: never 3 in a row, so `a` stays healthy."""
        lb, tracker, _ = setup()
        tracker.record_failure("a")
        tracker.record_failure("a")
        tracker.record_success("a")
        tracker.record_failure("a")
        tracker.record_failure("a")
        assert is_healthy(lb, "a")

    def test_unknown_backend_raises_key_error(self):
        """Recording results for a backend that doesn't exist raises KeyError."""
        _, tracker, _ = setup()
        with pytest.raises(KeyError):
            tracker.record_failure("ghost")
        with pytest.raises(KeyError):
            tracker.record_success("ghost")


class TestRecovery:

    def test_not_recovered_before_timeout(self):
        """Timeout is 30s; after only 29s refresh() leaves `a` unhealthy."""
        lb, tracker, clock = setup()
        trip(tracker, "a")
        clock.advance(29)
        tracker.refresh()
        assert not is_healthy(lb, "a")

    def test_recovered_once_timeout_has_passed(self):
        """After 30s, refresh() marks `a` healthy again."""
        lb, tracker, clock = setup()
        trip(tracker, "a")
        clock.advance(30)
        tracker.refresh()
        assert is_healthy(lb, "a")

    def test_refresh_leaves_healthy_backends_alone(self):
        """refresh() with nothing tripped changes nothing, however much time passes."""
        lb, tracker, clock = setup()
        clock.advance(1000)
        tracker.refresh()
        assert is_healthy(lb, "a") and is_healthy(lb, "b")


class TestProbation:

    def test_one_failure_right_after_recovery_trips_again(self):
        """Just recovered, so a single failure is enough to mark `a` unhealthy."""
        lb, tracker, clock = setup()
        trip(tracker, "a")
        clock.advance(31)
        tracker.refresh()
        tracker.record_failure("a")
        assert not is_healthy(lb, "a")

    def test_one_success_ends_probation(self):
        """Recovered, then a success: back to normal, one failure is no longer enough."""
        lb, tracker, clock = setup()
        trip(tracker, "a")
        clock.advance(31)
        tracker.refresh()
        tracker.record_success("a")
        tracker.record_failure("a")
        assert is_healthy(lb, "a")

    def test_tripping_again_restarts_the_timeout(self):
        """
        Re-tripped at t=31. At t=51 (20s later) it is still down.
        At t=61 (30s after the re-trip) it recovers.
        """
        lb, tracker, clock = setup()
        trip(tracker, "a")
        clock.advance(31)
        tracker.refresh()
        tracker.record_failure("a")   # re-trip

        clock.advance(20)
        tracker.refresh()
        assert not is_healthy(lb, "a")

        clock.advance(10)
        tracker.refresh()
        assert is_healthy(lb, "a")
