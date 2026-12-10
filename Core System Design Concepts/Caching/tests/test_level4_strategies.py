"""
LEVEL 4: Read / Write Strategies
================================

A cache sits in front of a slow database. The strategy decides what a write
does:
  - Cache-aside:   write the DB, then delete the cached copy.
  - Write-through: write the DB and the cache together.
  - Write-back:    write only the cache; push to the DB on flush() or eviction.

The tests count database reads and writes (db.reads / db.writes) to check
that each strategy touches the database exactly when it should.

Run only this level:  pytest test_level4_strategies.py -v
"""

import pytest

from challenge import CacheAside, LRUCache, SlowDatabase, WriteBack, WriteThrough


@pytest.fixture(params=[CacheAside, WriteThrough], ids=["cache_aside", "write_through"])
def reader_cls(request):
    """Both classes share the same read behavior."""
    return request.param


class TestReadPath:
    """read() for CacheAside and WriteThrough."""

    def test_miss_then_hit(self, reader_cls):
        """First read of u1 goes to the DB, second is served from the cache."""
        db = SlowDatabase({"u1": "Ann"})
        s = reader_cls(db, LRUCache(10))
        assert s.read("u1") == "Ann"
        assert s.read("u1") == "Ann"
        assert db.reads == 1, "the second read must be a cache hit"

    def test_missing_in_db_is_not_cached(self, reader_cls):
        """u9 is not in the DB: read twice returns None and asks the DB twice."""
        db = SlowDatabase()
        s = reader_cls(db, LRUCache(10))
        assert s.read("u9") is None
        assert s.read("u9") is None
        assert db.reads == 2, "a None from the DB must not be cached"

    def test_db_error_reaches_caller_and_nothing_cached(self, reader_cls):
        """db.get raises ConnectionError: read raises it, and the next read retries."""
        db = SlowDatabase({"k": 1})
        cache = LRUCache(10)
        s = reader_cls(db, cache)
        db.fail_on.add("k")
        with pytest.raises(ConnectionError):
            s.read("k")
        assert "k" not in cache
        db.fail_on.clear()
        assert s.read("k") == 1


class TestCacheAside:
    """Write = DB write + invalidate."""

    def test_docstring_timeline(self):
        """The CacheAside docstring example, step by step."""
        db = SlowDatabase({"u1": "Ann"})
        cache = LRUCache(10)
        s = CacheAside(db, cache)
        assert s.read("u1") == "Ann"
        assert s.read("u1") == "Ann"
        assert db.reads == 1
        s.write("u1", "Bob")
        assert db.writes == 1
        assert "u1" not in cache, "cache-aside deletes the entry on write"
        assert s.read("u1") == "Bob"
        assert db.reads == 2
        assert s.read("u9") is None
        assert s.read("u9") is None
        assert db.reads == 4

    def test_write_of_uncached_key(self):
        """Writing a key that was never read just writes the DB."""
        db = SlowDatabase()
        cache = LRUCache(10)
        CacheAside(db, cache).write("k", 5)
        assert db.peek("k") == 5
        assert "k" not in cache


class TestWriteThrough:
    """Write = DB write + cache update."""

    def test_docstring_timeline(self):
        """The WriteThrough docstring example: reads after writes never hit the DB."""
        db = SlowDatabase()
        cache = LRUCache(10)
        s = WriteThrough(db, cache)
        s.write("u1", "Ann")
        assert db.writes == 1
        assert "u1" in cache
        assert s.read("u1") == "Ann"
        s.write("u1", "Bob")
        assert s.read("u1") == "Bob"
        assert (db.reads, db.writes) == (0, 2)
        assert db.peek("u1") == "Bob"

    def test_failed_db_write_leaves_cache_unchanged(self):
        """If db.put raises, the cached value stays the old one."""
        db = SlowDatabase({"k": "old"})
        cache = LRUCache(10)
        s = WriteThrough(db, cache)
        s.read("k")

        def broken_put(key, value):
            raise ConnectionError("db down")

        db.put = broken_put
        with pytest.raises(ConnectionError):
            s.write("k", "new")
        assert cache.get("k") == "old", "DB first: a failed DB write must not touch the cache"


class TestWriteBack:
    """Write = cache only; DB on flush or dirty eviction."""

    def test_bad_capacity(self):
        """capacity 0 raises ValueError."""
        with pytest.raises(ValueError):
            WriteBack(SlowDatabase(), 0)

    def test_write_does_not_touch_db(self):
        """write a=1: db.writes stays 0, read a returns 1 with no DB read."""
        db = SlowDatabase()
        s = WriteBack(db, 5)
        s.write("a", 1)
        assert db.writes == 0
        assert s.read("a") == 1
        assert db.reads == 0
        assert s.dirty_keys() == {"a"}

    def test_many_writes_one_flush_write(self):
        """write a=1,2,3 then flush: one DB write with value 3."""
        db = SlowDatabase()
        s = WriteBack(db, 5)
        for v in (1, 2, 3):
            s.write("a", v)
        assert s.flush() == 1
        assert db.writes == 1
        assert db.peek("a") == 3
        assert s.dirty_keys() == set()
        assert s.flush() == 0
        assert db.writes == 1

    def test_flush_writes_every_dirty_key(self):
        """3 dirty keys + 1 clean (read) key: flush returns 3."""
        db = SlowDatabase({"r": 0})
        s = WriteBack(db, 10)
        s.read("r")
        for k in "xyz":
            s.write(k, k)
        assert s.flush() == 3
        assert db.writes == 3

    def test_read_loaded_key_is_clean(self):
        """A key loaded by read() is not dirty."""
        db = SlowDatabase({"a": 1})
        s = WriteBack(db, 5)
        s.read("a")
        assert s.dirty_keys() == set()

    def test_dirty_eviction_is_saved(self):
        """Capacity 1: write a=1, then write b=2 evicts dirty a -> DB gets a=1."""
        db = SlowDatabase()
        s = WriteBack(db, 1)
        s.write("a", 1)
        s.write("b", 2)
        assert db.peek("a") == 1, "a dirty value was lost on eviction"
        assert db.writes == 1
        assert s.dirty_keys() == {"b"}

    def test_clean_eviction_does_not_write(self):
        """Capacity 1: read a (clean), then read b evicts a with no DB write."""
        db = SlowDatabase({"a": 1, "b": 2})
        s = WriteBack(db, 1)
        s.read("a")
        s.read("b")
        assert db.writes == 0

    def test_dirty_keys_is_a_copy(self):
        """Changing the returned set does not change the strategy's state."""
        s = WriteBack(SlowDatabase(), 5)
        s.write("a", 1)
        s.dirty_keys().clear()
        assert s.dirty_keys() == {"a"}

    def test_docstring_timeline(self):
        """The capacity-2 WriteBack docstring example, step by step."""
        db = SlowDatabase({"c": 9})
        s = WriteBack(db, 2)
        s.write("a", 1)
        s.write("a", 2)
        s.write("a", 3)
        assert db.writes == 0
        assert s.flush() == 1
        assert db.peek("a") == 3
        assert s.flush() == 0
        s.write("b", 5)
        assert s.read("c") == 9
        assert db.writes == 1, "evicting clean a must not write"
        assert s.read("a") == 3
        assert db.writes == 2
        assert db.peek("b") == 5
        assert s.dirty_keys() == set()
