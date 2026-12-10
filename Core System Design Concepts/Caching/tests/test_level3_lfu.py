"""
LEVEL 3: LFU Cache
==================

LFU counts how many times each key is used. When full, it evicts the key
with the lowest count; ties go to the key used longest ago. This protects
long-term popular keys from a burst of one-off reads.

Run only this level:  pytest test_level3_lfu.py -v
"""

import time

import pytest

from challenge import LFUCache
from conftest import EvictionLog, fill


class TestBasics:
    """Same get/put/delete behavior as Level 1."""

    def test_capacity_must_be_at_least_one(self):
        """LFUCache(0) raises ValueError."""
        with pytest.raises(ValueError):
            LFUCache(0)

    def test_get_put_delete(self):
        """put a=1, get a -> 1, delete a -> True, get a -> default."""
        c = LFUCache(2)
        c.put("a", 1)
        assert c.get("a") == 1
        assert c.delete("a") is True
        assert c.delete("a") is False
        assert c.get("a", "D") == "D"
        assert len(c) == 0


class TestFrequency:
    """How the use count changes."""

    def test_new_key_starts_at_one(self):
        """put a: frequency 1."""
        c = fill(LFUCache(2), "a")
        assert c.frequency("a") == 1

    def test_get_and_update_add_one(self):
        """put a, get a, put a=2, get a: frequency 4."""
        c = fill(LFUCache(2), "a")
        c.get("a")
        c.put("a", 2)
        c.get("a")
        assert c.frequency("a") == 4

    def test_peeking_does_not_count(self):
        """`in`, keys(), len() and frequency() leave the count at 1."""
        c = fill(LFUCache(2), "a")
        "a" in c
        c.keys()
        len(c)
        c.frequency("a")
        assert c.frequency("a") == 1

    def test_missing_key_frequency_raises(self):
        """frequency('zzz') raises KeyError."""
        with pytest.raises(KeyError):
            LFUCache(2).frequency("zzz")

    def test_deleted_key_comes_back_at_one(self):
        """a used 5 times, deleted, put again: frequency 1."""
        c = fill(LFUCache(2), "a")
        for _ in range(4):
            c.get("a")
        c.delete("a")
        c.put("a", 1)
        assert c.frequency("a") == 1


class TestEviction:
    """Which key is evicted."""

    def test_lowest_frequency_evicted(self):
        """Capacity 2: put a, b, get a twice, put c evicts b."""
        log = EvictionLog()
        c = fill(LFUCache(2, on_evict=log), "ab")
        c.get("a")
        c.get("a")
        c.put("c", "c")
        assert sorted(c.keys()) == ["a", "c"]
        assert log.calls == [("b", "b")]

    def test_tie_broken_by_least_recent(self):
        """Capacity 3, all at frequency 1: the first-added key is evicted."""
        c = fill(LFUCache(3), "abc")
        c.put("d", "d")
        assert sorted(c.keys()) == ["b", "c", "d"]

    def test_tie_uses_recency_of_last_use(self):
        """a and b both reach freq 2; b was used earlier, so b goes."""
        c = fill(LFUCache(2), "ab")
        c.get("b")
        c.get("a")
        c.put("c", "c")
        assert "b" not in c, "b and a tie at 2; b's last use was before a's"
        assert "a" in c

    def test_new_key_is_never_the_victim(self):
        """Capacity 2 with a, b at high counts: put c still stores c."""
        c = fill(LFUCache(2), "ab")
        for _ in range(10):
            c.get("a")
            c.get("b")
        c.put("c", "c")
        assert "c" in c
        assert len(c) == 2

    def test_update_when_full_does_not_evict(self):
        """Capacity 2 holding a, b: put a=9 evicts nothing."""
        log = EvictionLog()
        c = fill(LFUCache(2, on_evict=log), "ab")
        c.put("a", 9)
        assert log.calls == []
        assert c.get("a") == 9

    def test_capacity_one(self):
        """Capacity 1: a new key always replaces the stored one."""
        c = LFUCache(1)
        c.put("a", 1)
        c.get("a")
        c.get("a")
        c.put("b", 2)
        assert c.keys() == ["b"]

    def test_scan_does_not_flush_popular_keys(self):
        """Hot keys h1, h2 (used 50x) survive 1000 one-off keys in a capacity-3 cache."""
        c = LFUCache(3)
        c.put("h1", 1)
        c.put("h2", 2)
        for _ in range(50):
            c.get("h1")
            c.get("h2")
        for i in range(1000):
            c.put(f"scan-{i}", i)
        assert "h1" in c and "h2" in c

    def test_docstring_timeline(self):
        """The capacity-3 timeline from the LFUCache docstring, step by step."""
        log = EvictionLog()
        c = fill(LFUCache(3, on_evict=log), "abc")
        c.get("a")
        c.get("a")
        c.get("b")
        c.put("d", "d")
        assert log.keys == ["c"]
        c.put("e", "e")
        assert log.keys == ["c", "d"]
        c.get("e")
        c.put("f", "f")
        assert log.keys == ["c", "d", "b"]
        assert c.frequency("a") == 3
        c.delete("a")
        c.put("a", "a")
        assert c.frequency("a") == 1


class TestStats:
    """Counters, same meaning as Level 1."""

    def test_counts(self):
        """1 hit, 1 miss, 1 eviction."""
        c = fill(LFUCache(1), "a")
        c.get("a")
        c.get("x")
        c.put("b", "b")
        s = c.stats()
        assert (s.hits, s.misses, s.evictions) == (1, 1, 1)


class TestPerformance:
    """get and put must be O(1) on average, eviction included."""

    def test_100k_operations_are_fast(self):
        """100 000 puts (90 000 evictions) + 100 000 gets on capacity 10 000 in under 3 s."""
        c = LFUCache(10_000)
        start = time.perf_counter()
        for i in range(100_000):
            c.put(i, i)
            c.get(i % 500)
        elapsed = time.perf_counter() - start
        assert len(c) == 10_000
        assert elapsed < 3.0, f"took {elapsed:.2f}s: finding the victim scans all keys"
