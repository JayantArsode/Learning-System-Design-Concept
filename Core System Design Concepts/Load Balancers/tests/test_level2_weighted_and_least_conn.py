"""
LEVEL 2: Weighted Round Robin + Least Connections
=================================================

Weighted round robin:
    A backend with weight 3 gets 3x the traffic of a backend with weight 1.
    It must also be SMOOTH: weights 5/1/1 should look like  a a b a c a a,
    not  a a a a a b c  (which slams `a` with a burst).

Least connections:
    Each request goes to the backend with the fewest open connections,
    so slow backends naturally receive less new work.

Run only this level:  pytest test_level2_weighted_and_least_conn.py -v
"""

from collections import Counter

import pytest

from challenge import (
    LeastConnectionsBalancer,
    NoHealthyBackendError,
    WeightedRoundRobinBalancer,
)
from conftest import make, max_run, pick_ids


class TestWeightedRoundRobin:

    def test_one_cycle_matches_weights(self):
        """Weights 5/1/1: in 7 requests, a serves 5, b serves 1, c serves 1."""
        lb = make(WeightedRoundRobinBalancer(), "abc", [5, 1, 1])
        assert Counter(pick_ids(lb, 7)) == {"a": 5, "b": 1, "c": 1}

    def test_many_cycles_match_weights(self):
        """Weights 3/1: over 40 requests, a serves exactly 30 and b exactly 10."""
        lb = make(WeightedRoundRobinBalancer(), "ab", [3, 1])
        assert Counter(pick_ids(lb, 40)) == {"a": 30, "b": 10}

    def test_heavy_backend_is_not_hit_in_long_bursts(self):
        """
        Smoothness: weights 5/1/1, so each 7-request cycle should never send
        more than 2 requests in a row to `a`. Cycles are checked one at a time
        because the end of one cycle and the start of the next may both be `a`.
        """
        lb = make(WeightedRoundRobinBalancer(), "abc", [5, 1, 1])
        ids = pick_ids(lb, 70)
        for start in range(0, 70, 7):
            cycle = ids[start:start + 7]
            assert max_run(cycle) <= 2, f"burst found in cycle {cycle}"

    def test_equal_weights_behave_like_plain_round_robin(self):
        """All weights 1: 30 requests split 10/10/10."""
        lb = make(WeightedRoundRobinBalancer(), "abc")
        assert Counter(pick_ids(lb, 30)) == {"a": 10, "b": 10, "c": 10}

    def test_unhealthy_backend_gets_nothing(self):
        """Even with the higher weight, an unhealthy `a` receives no traffic."""
        lb = make(WeightedRoundRobinBalancer(), "ab", [3, 1])
        lb.mark_unhealthy("a")
        assert set(pick_ids(lb, 10)) == {"b"}

    def test_recovery_restores_the_ratio(self):
        """
        After `a` recovers, traffic returns to roughly 3:1.
        One request of drift is allowed, since leftover selection state
        from the outage may shift a single pick.
        """
        lb = make(WeightedRoundRobinBalancer(), "ab", [3, 1])
        lb.mark_unhealthy("a")
        pick_ids(lb, 5)
        lb.mark_healthy("a")
        counts = Counter(pick_ids(lb, 40))
        assert abs(counts["a"] - 30) <= 1
        assert abs(counts["b"] - 10) <= 1

    def test_removing_a_backend_keeps_the_rest_balanced(self):
        """Remove c from 2/2/1: a and b (both weight 2) split traffic about 50/50."""
        lb = make(WeightedRoundRobinBalancer(), "abc", [2, 2, 1])
        pick_ids(lb, 5)
        lb.remove_backend("c")
        counts = Counter(pick_ids(lb, 40))
        assert set(counts) == {"a", "b"}
        assert abs(counts["a"] - 20) <= 1


class TestLeastConnections:

    def test_fresh_balancer_spreads_first_requests(self):
        """All start at 0 connections, so the first 3 requests go to a, b, c."""
        lb = make(LeastConnectionsBalancer(), "abc")
        assert pick_ids(lb, 3) == ["a", "b", "c"]

    def test_tie_goes_to_earliest_added_backend(self):
        """When counts are equal, the backend added first wins."""
        lb = make(LeastConnectionsBalancer(), "abc")
        assert lb.get_backend().id == "a"

    def test_finished_request_makes_backend_preferred(self):
        """a, b, c each have 1 open; b finishes, so the next request goes to b."""
        lb = make(LeastConnectionsBalancer(), "abc")
        pick_ids(lb, 3)
        lb.release("b")
        assert lb.get_backend().id == "b"

    def test_picks_the_least_loaded_backend(self):
        """Counts end at a=1, b=1, c=0, so the next request must go to c."""
        lb = make(LeastConnectionsBalancer(), "abc")
        pick_ids(lb, 3)       # a=1, b=1, c=1
        lb.release("a")       # a=0
        lb.release("c")       # c=0
        lb.get_backend()      # tie a/c -> a, now a=1
        assert lb.get_backend().id == "c"

    def test_slow_backend_receives_less_new_work(self):
        """
        `a` gets one request and never finishes (slow server).
        `b` finishes every request instantly, so all 20 later requests go to b.
        """
        lb = make(LeastConnectionsBalancer(), "ab")
        lb.get_backend()  # goes to a, never released
        served_by = []
        for _ in range(20):
            backend = lb.get_backend()
            served_by.append(backend.id)
            lb.release(backend.id)
        assert set(served_by) == {"b"}

    def test_unhealthy_backend_never_chosen(self):
        """An unhealthy backend is skipped even though it has 0 connections."""
        lb = make(LeastConnectionsBalancer(), "abc")
        lb.mark_unhealthy("a")
        assert "a" not in pick_ids(lb, 10)

    def test_all_unhealthy_raises(self):
        """No healthy backend means NoHealthyBackendError."""
        lb = make(LeastConnectionsBalancer(), "a")
        lb.mark_unhealthy("a")
        with pytest.raises(NoHealthyBackendError):
            lb.get_backend()
