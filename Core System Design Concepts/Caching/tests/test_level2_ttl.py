"""
LEVEL 2: TTL (Time To Live)
===========================

Each entry gets an expiry time. Once the clock reaches it, the entry is
treated exactly like a missing key. The cache is still LRU when full, but
expired entries are dropped before any live key is evicted.

The tests use a FakeClock, so "time" only moves when the test says so.

Run only this level:  pytest test_level2_ttl.py -v
"""

import pytest

from challenge import TTLCache
from conftest import EvictionLog, FakeClock


def make(capacity=10, default_ttl=None, on_evict=None):
    clock = FakeClock()
    return TTLCache(capacity, default_ttl=default_ttl, clock=clock, on_evict=on_evict), clock


class TestValidation:
    """Bad TTL values."""

    def test_bad_default_ttl(self):
        """default_ttl of 0 or -5 raises ValueError."""
        with pytest.raises(ValueError):
            TTLCache(3, default_ttl=0)
        with pytest.raises(ValueError):
            TTLCache(3, default_ttl=-5)

    def test_bad_put_ttl(self):
        """put with ttl=0 raises ValueError."""
        c, _ = make()
        with pytest.raises(ValueError):
            c.put("a", 1, ttl=0)

    def test_bad_capacity(self):
        """capacity 0 still raises ValueError, as in Level 1."""
        with pytest.raises(ValueError):
            TTLCache(0)


class TestExpiry:
    """When an entry stops being visible."""

    def test_live_before_ttl(self):
        """put a with ttl 10 at t=0: still there at t=9.99."""
        c, clock = make()
        c.put("a", 1, ttl=10)
        clock.set(9.99)
        assert c.get("a") == 1

    def test_expired_exactly_at_boundary(self):
        """put a with ttl 10 at t=0: gone at exactly t=10."""
        c, clock = make()
        c.put("a", 1, ttl=10)
        clock.set(10)
        assert c.get("a") is None, "now >= put_time + ttl means expired"

    def test_expired_looks_missing_everywhere(self):
        """After expiry: get is a miss, `in` is False, not in keys(), len is 0."""
        c, clock = make()
        c.put("a", 1, ttl=5)
        clock.advance(5)
        assert "a" not in c
        assert c.keys() == []
        assert len(c) == 0
        assert c.get("a", "D") == "D"
        assert c.delete("a") is False

    def test_default_ttl_used_when_none_given(self):
        """default_ttl 3: put a without ttl is gone at t=3."""
        c, clock = make(default_ttl=3)
        c.put("a", 1)
        clock.set(2.9)
        assert "a" in c
        clock.set(3)
        assert "a" not in c

    def test_put_ttl_overrides_default(self):
        """default_ttl 3, put a with ttl=100: still there at t=50."""
        c, clock = make(default_ttl=3)
        c.put("a", 1, ttl=100)
        clock.set(50)
        assert c.get("a") == 1

    def test_no_ttl_never_expires(self):
        """No default_ttl and no ttl: still there after a million seconds."""
        c, clock = make()
        c.put("a", 1)
        clock.advance(1_000_000)
        assert c.get("a") == 1

    def test_put_restarts_ttl(self):
        """put a ttl 10 at t=0, put again at t=8: lives until t=18."""
        c, clock = make(default_ttl=10)
        c.put("a", 1)
        clock.set(8)
        c.put("a", 2)
        clock.set(17.9)
        assert c.get("a") == 2
        clock.set(18)
        assert "a" not in c

    def test_get_does_not_extend_ttl(self):
        """Reading a key does not restart its TTL."""
        c, clock = make(default_ttl=10)
        c.put("a", 1)
        clock.set(9)
        c.get("a")
        clock.set(10)
        assert "a" not in c


class TestTTLRemaining:
    """ttl_remaining(key)."""

    def test_counts_down(self):
        """ttl 10 at t=0: 6.0 left at t=4."""
        c, clock = make()
        c.put("a", 1, ttl=10)
        clock.set(4)
        assert c.ttl_remaining("a") == pytest.approx(6.0)

    def test_none_for_no_ttl(self):
        """A key with no TTL returns None."""
        c, _ = make()
        c.put("a", 1)
        assert c.ttl_remaining("a") is None

    def test_key_error_when_missing_or_expired(self):
        """Missing key, and key at its expiry time, both raise KeyError."""
        c, clock = make()
        with pytest.raises(KeyError):
            c.ttl_remaining("nope")
        c.put("a", 1, ttl=10)
        clock.set(10)
        with pytest.raises(KeyError):
            c.ttl_remaining("a")


class TestEvictionWithExpiry:
    """Full cache: expired entries go before live ones."""

    def test_expired_entry_frees_room_without_eviction(self):
        """Capacity 2, a expired: put c keeps live b and evicts nothing."""
        log = EvictionLog()
        c, clock = make(capacity=2, on_evict=log)
        c.put("a", 1, ttl=5)
        c.put("b", 2, ttl=100)
        clock.set(6)
        c.put("c", 3)
        assert sorted(c.keys()) == ["b", "c"]
        assert log.calls == [], "dropping an expired entry is not an eviction"
        assert c.stats().evictions == 0

    def test_expired_dropped_even_if_it_was_most_recent(self):
        """Capacity 2: a (live, older use) survives; b (expired, newer use) goes."""
        c, clock = make(capacity=2)
        c.put("a", 1, ttl=100)
        c.put("b", 2, ttl=5)
        c.get("b")
        clock.set(6)
        c.put("c", 3)
        assert sorted(c.keys()) == ["a", "c"]

    def test_lru_eviction_when_nothing_expired(self):
        """Capacity 2, nothing expired: plain LRU, on_evict called."""
        log = EvictionLog()
        c, _ = make(capacity=2, default_ttl=100, on_evict=log)
        c.put("a", 1)
        c.put("b", 2)
        c.get("a")
        c.put("c", 3)
        assert log.calls == [("b", 2)]


class TestStats:
    """expirations vs evictions vs misses."""

    def test_expired_get_counts_miss_and_one_expiration(self):
        """Reading an expired key twice: 2 misses, but only 1 expiration."""
        c, clock = make()
        c.put("a", 1, ttl=1)
        clock.advance(1)
        c.get("a")
        c.get("a")
        s = c.stats()
        assert (s.hits, s.misses, s.expirations, s.evictions) == (0, 2, 1, 0)

    def test_each_expired_entry_counted_once(self):
        """3 entries expire; after any mix of calls, expirations == 3."""
        c, clock = make(capacity=5, default_ttl=1)
        for k in "abc":
            c.put(k, k)
        clock.advance(2)
        len(c)
        c.keys()
        "a" in c
        c.get("b")
        c.put("d", "d")
        c.keys()
        assert c.stats().expirations == 3


def test_docstring_timeline():
    """The capacity-2 timeline from the TTLCache docstring, step by step."""
    log = EvictionLog()
    c, clock = make(capacity=2, default_ttl=10, on_evict=log)
    c.put("a", 1)
    clock.set(4)
    c.put("b", 2, ttl=3)
    clock.set(6)
    assert c.get("b") == 2
    clock.set(7)
    assert c.get("b") is None
    assert c.stats().expirations == 1
    clock.set(8)
    c.put("a", 11)
    clock.set(9)
    c.put("c", 3)
    assert log.calls == []
    clock.set(12)
    c.put("d", 4)
    assert log.calls == [("a", 11)]
    assert c.stats().evictions == 1
    clock.set(17)
    assert len(c) == 2
    clock.set(19)
    assert "c" not in c
    assert len(c) == 1
