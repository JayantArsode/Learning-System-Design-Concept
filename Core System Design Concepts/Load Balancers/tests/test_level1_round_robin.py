"""
LEVEL 1: Backend registry + Round Robin
=======================================

Round robin hands requests to backends in a fixed circular order:
    request 1 -> a, request 2 -> b, request 3 -> c, request 4 -> a, ...

These tests check two things:
  1. The registry: adding, removing, and marking backends healthy/unhealthy.
  2. The rotation: every healthy backend gets an equal share of requests.

Run only this level:  pytest test_level1_round_robin.py -v
"""

from collections import Counter

import pytest

from challenge import Backend, NoHealthyBackendError, RoundRobinBalancer
from conftest import make, pick_ids


class TestRegistry:
    """Adding, removing and looking up backends."""

    def test_adding_same_id_twice_is_rejected(self):
        """Two backends cannot share an id: the second add raises ValueError."""
        lb = make(RoundRobinBalancer(), "a")
        with pytest.raises(ValueError):
            lb.add_backend(Backend(id="a"))

    def test_weight_must_be_positive(self):
        """A weight of 0 or less makes no sense, so add_backend raises ValueError."""
        lb = RoundRobinBalancer()
        with pytest.raises(ValueError):
            lb.add_backend(Backend(id="a", weight=0))
        with pytest.raises(ValueError):
            lb.add_backend(Backend(id="b", weight=-2))

    def test_unknown_backend_id_raises_key_error(self):
        """remove / mark_healthy / mark_unhealthy / release on a missing id raise KeyError."""
        lb = make(RoundRobinBalancer(), "a")
        for method in (lb.remove_backend, lb.mark_healthy, lb.mark_unhealthy, lb.release):
            with pytest.raises(KeyError):
                method("does-not-exist")

    def test_healthy_backends_keeps_insertion_order(self):
        """healthy_backends() lists only healthy ones, in the order they were added."""
        lb = make(RoundRobinBalancer(), "abc")
        lb.mark_unhealthy("b")
        assert [b.id for b in lb.healthy_backends()] == ["a", "c"]


class TestNoBackendAvailable:
    """What happens when there is nowhere to send the request."""

    def test_empty_balancer_raises(self):
        """With zero backends registered, get_backend raises NoHealthyBackendError."""
        with pytest.raises(NoHealthyBackendError):
            RoundRobinBalancer().get_backend()

    def test_all_backends_unhealthy_raises(self):
        """If every backend is unhealthy, get_backend raises NoHealthyBackendError."""
        lb = make(RoundRobinBalancer(), "ab")
        lb.mark_unhealthy("a")
        lb.mark_unhealthy("b")
        with pytest.raises(NoHealthyBackendError):
            lb.get_backend()

    def test_removing_last_backend_leaves_balancer_empty(self):
        """After the only backend is removed, routing raises NoHealthyBackendError."""
        lb = make(RoundRobinBalancer(), "a")
        lb.remove_backend("a")
        with pytest.raises(NoHealthyBackendError):
            lb.get_backend()


class TestRotation:
    """The round robin order itself."""

    def test_requests_go_in_circular_order(self):
        """Backends a, b, c serve requests as a, b, c, a, b, c, a."""
        lb = make(RoundRobinBalancer(), "abc")
        assert pick_ids(lb, 7) == ["a", "b", "c", "a", "b", "c", "a"]

    def test_unhealthy_backend_is_skipped(self):
        """With a unhealthy, 10 requests are split 5/5 between b and c."""
        lb = make(RoundRobinBalancer(), "abc")
        lb.mark_unhealthy("a")
        assert Counter(pick_ids(lb, 10)) == {"b": 5, "c": 5}

    def test_recovered_backend_rejoins_rotation(self):
        """After a is marked healthy again it gets its fair half of the traffic."""
        lb = make(RoundRobinBalancer(), "ab")
        lb.mark_unhealthy("a")
        pick_ids(lb, 3)
        lb.mark_healthy("a")
        assert Counter(pick_ids(lb, 10)) == {"a": 5, "b": 5}

    def test_removing_a_backend_mid_rotation_stays_fair(self):
        """Remove b halfway through: a, c and d still get exactly equal shares."""
        lb = make(RoundRobinBalancer(), "abcd")
        pick_ids(lb, 6)
        lb.remove_backend("b")
        assert Counter(pick_ids(lb, 30)) == {"a": 10, "c": 10, "d": 10}

    def test_adding_a_backend_mid_rotation_includes_it(self):
        """Add c halfway through: from then on a, b, c share traffic equally."""
        lb = make(RoundRobinBalancer(), "ab")
        pick_ids(lb, 3)
        lb.add_backend(Backend(id="c"))
        assert Counter(pick_ids(lb, 30)) == {"a": 10, "b": 10, "c": 10}


class TestConnectionCounting:
    """get_backend() opens a connection, release() closes it."""

    def test_get_backend_increments_and_release_decrements(self):
        """3 requests over a, b means a has 2 open; releasing one leaves 1."""
        lb = make(RoundRobinBalancer(), "ab")
        a = lb.get_backend()  # a
        lb.get_backend()      # b
        lb.get_backend()      # a again
        assert a.active_connections == 2
        lb.release("a")
        assert a.active_connections == 1

    def test_release_never_goes_below_zero(self):
        """Extra releases are ignored: the count stays at 0, never negative."""
        lb = make(RoundRobinBalancer(), "a")
        lb.release("a")
        lb.release("a")
        assert lb.get_backend().active_connections == 1
