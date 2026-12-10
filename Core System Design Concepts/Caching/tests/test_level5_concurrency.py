"""
LEVEL 5: Thread Safety + Cache Stampede
=======================================

Part A: many threads use the same cache at once. Nothing may crash, the
cache may never grow past its capacity, and the counters must add up.

Part B: a cache stampede. When a hot key is missing and many requests arrive
together, they should share ONE database call instead of each making their
own.

Note: thread bugs are timing dependent. A pass doesn't prove the code is
correct, but a failure always means there is a bug.

Run only this level:  pytest test_level5_concurrency.py -v
"""

import random
import threading
import time

import pytest

from challenge import LFUCache, LRUCache, SlowDatabase, StampedeProtectedReader, TTLCache
from conftest import run_in_threads


def _caches():
    return [
        pytest.param(lambda: LRUCache(50), id="lru"),
        pytest.param(lambda: TTLCache(50, default_ttl=0.01), id="ttl"),
        pytest.param(lambda: LFUCache(50), id="lfu"),
    ]


class TestThreadSafeCaches:
    """Levels 1-3 under concurrent use."""

    @pytest.mark.parametrize("factory", _caches())
    def test_mixed_load_keeps_invariants(self, factory):
        """8 threads x 2000 mixed get/put/delete: no crash, len <= 50, hits+misses == gets."""
        cache = factory()
        gets_per_thread = []
        lock = threading.Lock()

        def worker(seed):
            rng = random.Random(seed)
            gets = 0
            for _ in range(2000):
                k = rng.randrange(200)
                op = rng.random()
                if op < 0.5:
                    cache.get(k)
                    gets += 1
                elif op < 0.95:
                    cache.put(k, k)
                else:
                    cache.delete(k)
                assert len(cache) <= 50
            with lock:
                gets_per_thread.append(gets)

        run_in_threads([lambda s=s: worker(s) for s in range(8)])
        s = cache.stats()
        assert len(cache) <= 50
        assert s.hits + s.misses == sum(gets_per_thread), "a get was lost or double counted"

    def test_lru_eviction_count_is_exact(self):
        """8 threads each put 500 unique keys into capacity 100: exactly 3900 evictions."""
        evicted = []
        cache = LRUCache(100, on_evict=lambda k, v: evicted.append(k))

        def worker(t):
            for i in range(500):
                cache.put((t, i), i)

        run_in_threads([lambda t=t: worker(t) for t in range(8)])
        assert len(cache) == 100
        assert cache.stats().evictions == 3900
        assert len(evicted) == 3900
        assert len(set(evicted)) == 3900, "a key was evicted twice"


class TestStampede:
    """StampedeProtectedReader: one DB call per missing key at a time."""

    def test_concurrent_misses_share_one_db_call(self):
        """20 threads read missing 'home' together: db.reads == 1, all get the value."""
        db = SlowDatabase({"home": "<html>"}, delay=0.2)
        r = StampedeProtectedReader(db, LRUCache(10))
        results = []
        lock = threading.Lock()
        barrier = threading.Barrier(20)

        def worker():
            barrier.wait()
            v = r.read("home")
            with lock:
                results.append(v)

        run_in_threads([worker] * 20)
        assert results == ["<html>"] * 20
        assert db.reads == 1, f"stampede: {db.reads} DB calls for one key"
        r.read("home")
        assert db.reads == 1, "after loading, reads are cache hits"

    def test_different_keys_load_in_parallel(self):
        """5 threads read a + 5 read b (DB delay 0.3 s): 2 DB calls, done in under 0.5 s."""
        db = SlowDatabase({"a": 1, "b": 2}, delay=0.3)
        r = StampedeProtectedReader(db, LRUCache(10))
        barrier = threading.Barrier(10)

        def reader(k):
            barrier.wait()
            r.read(k)

        start = time.perf_counter()
        run_in_threads([lambda: reader("a")] * 5 + [lambda: reader("b")] * 5)
        elapsed = time.perf_counter() - start
        assert db.reads == 2
        assert elapsed < 0.5, f"took {elapsed:.2f}s: loading a blocked loading b"

    def test_failure_reaches_all_waiters_and_is_retried(self):
        """The single DB call fails: all 10 threads raise, nothing cached, next read retries."""
        db = SlowDatabase({"k": 7}, delay=0.2)
        db.fail_on.add("k")
        cache = LRUCache(10)
        r = StampedeProtectedReader(db, cache)
        barrier = threading.Barrier(10)
        failures = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            try:
                r.read("k")
            except Exception as e:  # noqa: BLE001
                with lock:
                    failures.append(e)

        run_in_threads([worker] * 10)
        assert len(failures) == 10, "every waiting thread must see the failure"
        assert db.reads == 1
        assert "k" not in cache
        db.fail_on.clear()
        assert r.read("k") == 7
        assert db.reads == 2

    def test_missing_in_db_not_cached(self):
        """A key the DB doesn't have returns None and is asked again next time."""
        db = SlowDatabase()
        r = StampedeProtectedReader(db, LRUCache(10))
        assert r.read("x") is None
        assert r.read("x") is None
        assert db.reads == 2
