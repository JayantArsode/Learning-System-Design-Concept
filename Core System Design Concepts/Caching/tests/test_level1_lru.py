"""
LEVEL 1: LRU Cache
==================

An LRU cache holds at most `capacity` keys. When a new key arrives and it is
full, it throws out the key that was used longest ago. "Used" means get() or
put(); peeking with `in`, keys() or len() does not count.

These tests check:
  1. Basic get/put/delete and the `default` for misses.
  2. Which key gets evicted, and that on_evict is told about it.
  3. Hit/miss/eviction counters.
  4. Speed: 100 000 operations must be quick.

Run only this level:  pytest test_level1_lru.py -v
"""

import time

import pytest

from challenge import CacheStats, LRUCache
from conftest import EvictionLog, fill


class TestBasics:
    """Storing, reading, updating and deleting keys."""

    def test_capacity_must_be_at_least_one(self):
        """LRUCache(0) and LRUCache(-1) raise ValueError."""
        with pytest.raises(ValueError):
            LRUCache(0)
        with pytest.raises(ValueError):
            LRUCache(-1)

    def test_put_then_get(self):
        """put a=1 then get a returns 1."""
        c = LRUCache(2)
        c.put("a", 1)
        assert c.get("a") == 1

    def test_missing_key_returns_default(self):
        """get on a missing key returns None, or the given default."""
        c = LRUCache(2)
        assert c.get("x") is None
        assert c.get("x", "fallback") == "fallback"

    def test_none_is_a_storable_value(self):
        """put a=None: get a with default 'D' returns None, not 'D'."""
        c = LRUCache(2)
        c.put("a", None)
        assert c.get("a", "D") is None
        assert "a" in c

    def test_update_replaces_value(self):
        """put a=1 then put a=2: get a is 2 and len stays 1."""
        c = LRUCache(2)
        c.put("a", 1)
        c.put("a", 2)
        assert c.get("a") == 2
        assert len(c) == 1

    def test_delete(self):
        """delete returns True for a stored key, False the second time."""
        c = fill(LRUCache(3), "ab")
        assert c.delete("a") is True
        assert c.delete("a") is False
        assert "a" not in c
        assert len(c) == 1

    def test_len_and_contains(self):
        """After put a, b: len 2, 'a' in cache, 'z' not in cache."""
        c = fill(LRUCache(3), "ab")
        assert len(c) == 2
        assert "a" in c
        assert "z" not in c


class TestEvictionOrder:
    """Which key is thrown out when the cache is full."""

    def test_oldest_unused_key_is_evicted(self):
        """Capacity 2: put a, b, c evicts a."""
        c = fill(LRUCache(2), "abc")
        assert c.keys() == ["b", "c"]

    def test_get_marks_key_as_recent(self):
        """Capacity 2: put a, b, get a, put c evicts b, not a."""
        c = fill(LRUCache(2), "ab")
        c.get("a")
        c.put("c", "c")
        assert "a" in c, "a was used after b, so b is the least recently used"
        assert "b" not in c

    def test_put_update_marks_key_as_recent(self):
        """Capacity 2: put a, b, put a=9, put c evicts b."""
        c = fill(LRUCache(2), "ab")
        c.put("a", 9)
        c.put("c", "c")
        assert c.keys() == ["a", "c"]

    def test_contains_and_keys_do_not_mark_recent(self):
        """Capacity 2: put a, b, check 'a' in cache, put c still evicts a."""
        c = fill(LRUCache(2), "ab")
        assert "a" in c
        c.keys()
        len(c)
        c.put("c", "c")
        assert "a" not in c, "`in`, keys() and len() must not count as a use"

    def test_missed_get_changes_nothing(self):
        """A get on a missing key does not change the order."""
        c = fill(LRUCache(3), "abc")
        c.get("zzz")
        assert c.keys() == ["a", "b", "c"]

    def test_update_when_full_does_not_evict(self):
        """Capacity 2 holding a, b: put b=99 keeps both keys."""
        log = EvictionLog()
        c = fill(LRUCache(2, on_evict=log), "ab")
        c.put("b", 99)
        assert sorted(c.keys()) == ["a", "b"]
        assert log.calls == []

    def test_capacity_one(self):
        """Capacity 1: every new key replaces the previous one."""
        c = LRUCache(1)
        for k in "abcd":
            c.put(k, k)
            assert c.keys() == [k]

    def test_full_docstring_timeline(self):
        """The capacity-3 timeline from the LRUCache docstring, step by step."""
        log = EvictionLog()
        c = LRUCache(3, on_evict=log)
        c.put("a", 1)
        c.put("b", 2)
        c.put("c", 3)
        assert c.keys() == ["a", "b", "c"]
        assert c.get("a") == 1
        assert c.keys() == ["b", "c", "a"]
        assert c.get("z") is None
        c.put("d", 4)
        assert c.keys() == ["c", "a", "d"]
        assert log.calls == [("b", 2)]
        c.put("c", 30)
        assert c.keys() == ["a", "d", "c"]
        assert "a" in c
        c.put("e", 5)
        assert c.keys() == ["d", "c", "e"]
        assert c.delete("d") is True
        assert c.delete("d") is False
        c.put("f", 6)
        assert c.keys() == ["c", "e", "f"]
        assert log.keys == ["b", "a"], "delete must not call on_evict"


class TestOnEvict:
    """The on_evict callback."""

    def test_called_with_key_and_value(self):
        """Capacity 1: put a=1, put b=2 calls on_evict('a', 1) once."""
        log = EvictionLog()
        c = LRUCache(1, on_evict=log)
        c.put("a", 1)
        c.put("b", 2)
        assert log.calls == [("a", 1)]

    def test_not_called_for_delete_or_overwrite(self):
        """delete and overwriting a key never call on_evict."""
        log = EvictionLog()
        c = fill(LRUCache(2, on_evict=log), "ab")
        c.put("a", 5)
        c.delete("b")
        assert log.calls == []


class TestStats:
    """Hit, miss and eviction counters."""

    def test_counts(self):
        """2 hits, 3 misses and 1 eviction are counted exactly."""
        c = fill(LRUCache(2), "ab")
        c.get("a")
        c.get("b")
        c.get("x")
        c.get("y")
        c.put("c", "c")
        c.get("a")  # evicted -> miss
        s = c.stats()
        assert (s.hits, s.misses, s.evictions) == (2, 3, 1)
        assert s.expirations == 0

    def test_put_and_contains_do_not_count(self):
        """put, `in`, keys() and len() never change hits or misses."""
        c = fill(LRUCache(5), "abc")
        "a" in c
        "z" in c
        c.keys()
        len(c)
        assert c.stats() == CacheStats()

    def test_stats_is_a_copy(self):
        """Changing the returned CacheStats does not change the cache's counters."""
        c = LRUCache(2)
        c.get("x")
        s = c.stats()
        s.misses = 100
        assert c.stats().misses == 1


class TestPerformance:
    """get and put must be O(1) on average."""

    def test_100k_operations_are_fast(self):
        """100 000 puts + 100 000 gets on a capacity-10 000 cache run in under 2 s."""
        c = LRUCache(10_000)
        start = time.perf_counter()
        for i in range(100_000):
            c.put(i, i)
            c.get(i - 5_000)
        elapsed = time.perf_counter() - start
        assert len(c) == 10_000
        assert elapsed < 2.0, f"took {elapsed:.2f}s: some operation scans all keys"
