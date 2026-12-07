"""
LEVEL 3: Consistent Hashing (sticky routing)
============================================

Every request carries a key (e.g. a user id). The same key should always land
on the same backend, which is useful for caches and sessions.

The "consistent" part: when a backend is added, removed or goes down, only a
small slice of keys moves. Keys on untouched backends stay where they were.

Run only this level:  pytest test_level3_consistent_hash.py -v
"""

import time
from collections import Counter

import pytest

from challenge import Backend, ConsistentHashBalancer, NoHealthyBackendError
from conftest import make, mapping

KEYS = [f"user-{i}" for i in range(2000)]


class TestBasics:

    def test_key_is_required(self):
        """Hashing needs a key: get_backend() with no key raises ValueError."""
        lb = make(ConsistentHashBalancer(), "abc")
        with pytest.raises(ValueError):
            lb.get_backend()

    def test_same_key_always_same_backend(self):
        """'alice' hits the same backend on all 100 requests."""
        lb = make(ConsistentHashBalancer(), "abc")
        first = lb.get_backend("alice").id
        for _ in range(100):
            assert lb.get_backend("alice").id == first

    def test_two_balancers_agree(self):
        """Two separate balancers with the same backends route every key the same way."""
        first = mapping(make(ConsistentHashBalancer(), "abcd"), KEYS)
        second = mapping(make(ConsistentHashBalancer(), "abcd"), KEYS)
        assert first == second

    def test_single_backend_gets_everything(self):
        """With only `a`, every key maps to `a`."""
        lb = make(ConsistentHashBalancer(), "a")
        assert set(mapping(lb, KEYS).values()) == {"a"}

    def test_one_healthy_backend_serves_every_key(self):
        """
        a down, b up: every key must go to b. Keys near the END of the ring
        have to wrap around to the start to find b, and must never get None.
        """
        lb = make(ConsistentHashBalancer(), "ab")
        lb.mark_unhealthy("a")
        for key in KEYS:
            backend = lb.get_backend(key)
            assert backend is not None and backend.id == "b", f"{key} got {backend}"
            lb.release(backend.id)

    def test_all_unhealthy_raises(self):
        """No healthy backend means NoHealthyBackendError."""
        lb = make(ConsistentHashBalancer(), "ab")
        lb.mark_unhealthy("a")
        lb.mark_unhealthy("b")
        with pytest.raises(NoHealthyBackendError):
            lb.get_backend("x")


class TestBalance:

    def test_keys_are_spread_reasonably_evenly(self):
        """
        4 backends, 2000 keys: the ideal is 25% each. Every backend
        must end up with between 15% and 35%.
        """
        lb = make(ConsistentHashBalancer(replicas=100), "abcd")
        counts = Counter(mapping(lb, KEYS).values())
        assert set(counts) == set("abcd")
        for backend_id, count in counts.items():
            share = count / len(KEYS)
            assert 0.15 <= share <= 0.35, f"{backend_id} has {share:.0%} of keys"


class TestMinimalMovement:

    def test_removing_a_backend_only_moves_its_own_keys(self):
        """Remove b: keys that were on a, c, d stay put; only b's keys move."""
        lb = make(ConsistentHashBalancer(), "abcd")
        before = mapping(lb, KEYS)
        lb.remove_backend("b")
        after = mapping(lb, KEYS)
        for key in KEYS:
            if before[key] == "b":
                assert after[key] != "b"
            else:
                assert after[key] == before[key], f"{key} moved for no reason"

    def test_adding_a_backend_only_takes_keys_for_itself(self):
        """
        Add e to a, b, c, d: every key that moves must move TO e, and
        roughly 1/5 of keys should move (10% to 35% is allowed).
        """
        lb = make(ConsistentHashBalancer(), "abcd")
        before = mapping(lb, KEYS)
        lb.add_backend(Backend(id="e"))
        after = mapping(lb, KEYS)
        moved = [k for k in KEYS if before[k] != after[k]]
        assert all(after[k] == "e" for k in moved)
        assert 0.10 <= len(moved) / len(KEYS) <= 0.35

    def test_unhealthy_backend_keys_move_and_come_back(self):
        """
        c goes down: only c's keys move elsewhere.
        c comes back: the whole mapping is exactly as it was before.
        """
        lb = make(ConsistentHashBalancer(), "abcd")
        before = mapping(lb, KEYS)

        lb.mark_unhealthy("c")
        during = mapping(lb, KEYS)
        for key in KEYS:
            if before[key] == "c":
                assert during[key] != "c"
            else:
                assert during[key] == before[key]

        lb.mark_healthy("c")
        assert mapping(lb, KEYS) == before


class TestPerformance:

    def test_lookups_are_fast_with_many_backends(self):
        """50 backends x 100 virtual nodes: 20,000 lookups finish in under 3 seconds."""
        lb = ConsistentHashBalancer(replicas=100)
        for i in range(50):
            lb.add_backend(Backend(id=f"server-{i}"))
        start = time.perf_counter()
        for i in range(20000):
            lb.get_backend(f"key-{i}")
        assert time.perf_counter() - start < 3.0
