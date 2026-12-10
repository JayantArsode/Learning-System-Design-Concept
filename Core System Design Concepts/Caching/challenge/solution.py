"""
Caching Challenge (empty template)
==================================

This is the clean starting point. Don't edit it: copy it to
``solution.py`` (same folder) and write your code there.

The tests in ``../tests`` check ``solution.py``. From that folder:

    pytest test_level1_lru.py -v   (one level)
    pytest -v                      (everything)

Standard library only.

What a cache is
---------------
A cache is a small, fast store that keeps copies of data whose real home
is slow (a database, a remote API, a disk). Reads that find the data in
the cache are **hits** (fast); reads that don't are **misses** (go to the
slow source). A cache is always smaller than the data behind it, so when
it is full something must be thrown out: that choice is the **eviction
policy**. Cached copies can also go stale, so entries may get a **TTL**
(time to live) after which they stop counting.

Levels
------
1. ``LRUCache``      evict the Least Recently Used key.
2. ``TTLCache``      entries expire after a time to live.
3. ``LFUCache``      evict the Least Frequently Used key.
4. Read/write strategies in front of a slow database:
   ``CacheAside``, ``WriteThrough``, ``WriteBack``.
5. Thread safety for Levels 1-3, plus ``StampedeProtectedReader``
   (many threads miss the same key -> only one database call).

Do's
----
- Every ``get`` and ``put`` should be O(1) on average. The performance
  tests do 100 000 operations on a cache holding 10 000 keys, so looking
  through every key on each operation is too slow.
- Keep ``stats()`` exact: every ``get`` is exactly one hit or one miss.
- Raise the errors the docstrings list, with the listed exception types.

Think about
-----------
- LRU vs LFU: which one survives a one-off scan of a million keys
  (e.g. a nightly report job)? Which one gets stuck holding keys that
  were popular last week but never again?
- TTL vs invalidation: which gives fresher data? Which is simpler when
  many services write to the same database?
- Cache-aside deletes the cache entry on write instead of updating it.
  Draw the timeline where "update the cache" leaves a stale value
  forever with two concurrent writers.
- Write-back is the fastest for writes. What exactly is lost if the
  cache process crashes before ``flush()``?
- A hot key expires and 10 000 requests arrive in the same millisecond.
  What happens to the database without stampede protection?
- How would you shard this cache across 10 machines? (Hint: Load
  Balancers, Level 3.)

Extension ideas
---------------
- Add jitter to TTLs so keys written together don't all expire together.
- Refresh-ahead: reload a hot key shortly *before* it expires.
- A size-aware cache: capacity in bytes instead of number of keys.
- A two-tier cache: small in-process LRU in front of a bigger shared one.
"""

from __future__ import annotations

import copy
import threading
import time
from dataclasses import dataclass
from typing import (
    Any,
    Callable,
    DefaultDict,
    Dict,
    Hashable,
    Iterable,
    List,
    Optional,
    Set,
    Tuple,
)
from collections import OrderedDict, defaultdict
import heapq

# --------------------------------------------------------------------------- #
# Provided helpers (do not change)
# --------------------------------------------------------------------------- #


@dataclass
class CacheStats:
    """
    Counters describing how a cache has been used so far.

    Attributes
    ----------
    hits : int, default 0
        ``get`` calls that found a live entry.
    misses : int, default 0
        ``get`` calls that found nothing (missing or expired).
    evictions : int, default 0
        Entries thrown out to make room for a new key (capacity full).
    expirations : int, default 0
        Entries removed because their TTL ran out (Level 2 only).
    """

    hits: int = 0
    misses: int = 0
    evictions: int = 0
    expirations: int = 0


class SlowDatabase:
    """
    A fake database: a dict that is slow and counts every call.

    This is the "real home" of the data in Levels 4 and 5. It is already
    implemented; don't change it.

    Parameters
    ----------
    data : dict, optional
        Starting rows. Copied, so the caller's dict is not modified.
    delay : float, default 0.0
        Seconds every ``get`` / ``put`` sleeps, to simulate a slow call.

    Attributes
    ----------
    reads : int
        Number of ``get`` calls so far.
    writes : int
        Number of ``put`` calls so far.
    fail_on : set
        Keys whose ``get`` raises ``ConnectionError`` (to simulate outages).

    Notes
    -----
    - ``get`` of a key that is not stored returns ``None``.
    - Safe to call from many threads.
    """

    def __init__(
        self, data: Optional[Dict[Hashable, Any]] = None, delay: float = 0.0
    ) -> None:
        self._data: Dict[Hashable, Any] = dict(data or {})
        self.delay = delay
        self.reads = 0
        self.writes = 0
        self.fail_on: Set[Hashable] = set()
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> Any:
        """Return the stored value for ``key``, or ``None`` if not stored."""
        with self._lock:
            self.reads += 1
        if self.delay:
            time.sleep(self.delay)
        if key in self.fail_on:
            raise ConnectionError(f"database unavailable for {key!r}")
        with self._lock:
            return self._data.get(key)

    def put(self, key: Hashable, value: Any) -> None:
        """Store ``value`` under ``key``."""
        with self._lock:
            self.writes += 1
        if self.delay:
            time.sleep(self.delay)
        with self._lock:
            self._data[key] = value

    def peek(self, key: Hashable) -> Any:
        """Read a value WITHOUT counting it as a read (for tests)."""
        with self._lock:
            return self._data.get(key)


# --------------------------------------------------------------------------- #
# LEVEL 1: LRU cache
# --------------------------------------------------------------------------- #


class LRUCache:
    """
    A fixed-size key/value cache that evicts the Least Recently Used key.

    Why it exists: recently used data is likely to be used again soon
    (a user's profile while they browse). Keeping the most recent keys
    gives a high hit rate with very little bookkeeping.

    Parameters
    ----------
    capacity : int
        Maximum number of keys stored at once. Must be >= 1.
    on_evict : callable, optional
        Called as ``on_evict(key, value)`` every time a key is evicted
        to make room (Level 4's ``WriteBack`` relies on this).

    Raises
    ------
    ValueError
        If ``capacity < 1``.

    Notes
    -----
    What counts as "using" a key:

    ============================  ============  =========  ===========
    Call                          Marks used?   Stats      Evicts?
    ============================  ============  =========  ===========
    ``get(k)``, k present         yes           hits+1     no
    ``get(k)``, k missing         no            misses+1   no
    ``put(k, v)``, k present      yes           none       no
    ``put(k, v)``, k new, room    yes           none       no
    ``put(k, v)``, k new, full    yes           evicts+1   yes, 1 key
    ``delete(k)``                 (removed)     none       no
    ``k in cache``                **no**        none       no
    ``keys()``, ``len(cache)``    **no**        none       no
    ============================  ============  =========  ===========

    - Updating an existing key never evicts anything, even when full.
    - ``on_evict`` is called only for capacity evictions, never for
      ``delete`` or for overwriting a key.
    - ``None`` is a valid value. ``get`` must tell "stored None" and
      "missing" apart via ``default``.

    Bad vs Good (capacity 2)::

        put a, put b, get a, put c
        Bad : evicts a   (a was added first, but it was used after b)
        Good: evicts b   (b is the least recently USED)

    Examples
    --------
    Full timeline, capacity 3::

        put a=1, put b=2, put c=3     keys() -> [a, b, c]   (oldest first)
        get a           -> 1          keys() -> [b, c, a]   hits=1
        get z           -> None       keys() unchanged      misses=1
        put d=4         -> evicts b   keys() -> [c, a, d]   evictions=1
                                      on_evict(b, 2) called
        put c=30        -> update     keys() -> [a, d, c]   nothing evicted
        "a" in cache    -> True       keys() still [a, d, c]
        put e=5         -> evicts a   keys() -> [d, c, e]
        delete d        -> True       keys() -> [c, e]
        delete d        -> False
        put f=6         -> fits       keys() -> [c, e, f]   no eviction

    Capacity 1: every new key evicts the previous one.
    """

    def __init__(
        self, capacity: int, on_evict: Optional[Callable[[Hashable, Any], None]] = None
    ) -> None:
        if capacity <= 0:
            raise ValueError("Capacity is should be greater than equal to 1.")
        self.capacity: int = capacity
        self.cache: OrderedDict[Hashable, str] = OrderedDict()
        self.cache_stats: CacheStats = CacheStats()
        self.on_evict: Optional[Callable[[Hashable, Any], None]] = on_evict
        self.rlock = threading.RLock()

    def get(self, key: Hashable, default: Any = None) -> Any:
        """
        Return the value for ``key`` and mark it as most recently used.

        Parameters
        ----------
        key : hashable
            The key to look up.
        default : any, default None
            Returned when the key is not in the cache.

        Returns
        -------
        any
            The stored value, or ``default`` on a miss.

        Notes
        -----
        Counts exactly one hit or one miss in ``stats()``.
        """
        with self.rlock:
            hit_value = self.cache.get(key, default)

            if hit_value != default:
                self.cache_stats.hits += 1
                # Most recently used keys live at the end.
                self.cache.move_to_end(key, last=True)
                return hit_value
            self.cache_stats.misses += 1
            return hit_value

    def put(self, key: Hashable, value: Any) -> None:
        """
        Insert or update ``key`` and mark it as most recently used.

        Parameters
        ----------
        key : hashable
            The key to store.
        value : any
            The value to store (may be ``None``).

        Notes
        -----
        - Key already present: replace the value, no eviction.
        - New key and cache full: evict the least recently used key
          first (count it, call ``on_evict``), then insert.
        """
        with self.rlock:
            if key not in self.cache and len(self.cache) >= self.capacity:
                # The front holds the least recently used key.
                evicted_key, evicted_value = self.cache.popitem(last=False)
                if self.on_evict:
                    self.on_evict(evicted_key, evicted_value)
                self.cache_stats.evictions += 1
            self.cache[key] = value
            # Most recently used keys live at the end.
            self.cache.move_to_end(key, last=True)

    def delete(self, key: Hashable) -> bool:
        """
        Remove ``key`` from the cache.

        Parameters
        ----------
        key : hashable
            The key to remove.

        Returns
        -------
        bool
            ``True`` if the key was present, ``False`` otherwise.
            Deleting a missing key is not an error.
        """
        with self.rlock:
            delete_key = self.cache.pop(key, None)
            return True if delete_key else False

    def keys(self) -> List[Hashable]:
        """
        List the stored keys from least to most recently used.

        Returns
        -------
        list
            Keys, oldest use first. Does not change recency or stats.
        """
        with self.rlock:
            return list(self.cache.keys())

    def stats(self) -> CacheStats:
        """
        Return a snapshot of the counters.

        Returns
        -------
        CacheStats
            A copy: changing it must not affect the cache.
        """
        with self.rlock:
            return copy.deepcopy(self.cache_stats)

    def __len__(self) -> int:
        """Number of keys currently stored."""
        with self.rlock:
            return len(self.cache)

    def __contains__(self, key: Hashable) -> bool:
        """True if ``key`` is stored. Does not change recency or stats."""
        with self.rlock:
            return True if key in self.cache else False


# --------------------------------------------------------------------------- #
# LEVEL 2: TTL cache
# --------------------------------------------------------------------------- #


class TTLCache(LRUCache):
    """
    An LRU cache whose entries also expire after a time to live (TTL).

    Why it exists: cached copies go stale when the real data changes.
    A TTL puts an upper bound on how stale a value can be
    ("prices may be up to 60 s old").

    Parameters
    ----------
    capacity : int
        Maximum number of keys stored at once. Must be >= 1.
    default_ttl : float, optional
        TTL in seconds for ``put`` calls that don't pass one.
        ``None`` means entries never expire unless given a ``ttl``.
    clock : callable, default time.monotonic
        Returns the current time in seconds. Tests pass a fake clock.
    on_evict : callable, optional
        Same as ``LRUCache``. Called for capacity evictions only,
        **not** for expirations.

    Raises
    ------
    ValueError
        If ``capacity < 1`` or ``default_ttl`` is given and ``<= 0``.

    Notes
    -----
    - An entry put at time ``t`` with TTL ``T`` is live while
      ``now < t + T`` and **expired from** ``now >= t + T`` (the exact
      boundary is already expired).
    - ``put`` on an existing key restarts its TTL from now.
    - An expired entry behaves exactly like a missing one everywhere:
      ``get`` is a miss, ``in`` is False, it is not in ``keys()`` and
      not counted by ``len()``.
    - Each expired entry adds 1 to ``expirations`` exactly once, when
      the cache notices and drops it. It is **not** an eviction.
    - When a new key arrives and the cache is full, expired entries are
      dropped first. Only if that frees no room is the least recently
      used live key evicted.
    - Recency (LRU order) works exactly as in Level 1.
    - Correct over time is enough for memory: an expired entry may sit
      in memory until the cache notices it, but no call may ever return
      or count it as live.

    State of one entry:

    =========  ===============================  ==================
    State      When                             Seen by get/in/len
    =========  ===============================  ==================
    LIVE       ``now < put_time + ttl``         yes
    EXPIRED    ``now >= put_time + ttl``        no (like missing)
    GONE       deleted, evicted or dropped      no
    =========  ===============================  ==================

    Examples
    --------
    Capacity 2, default_ttl 10, clock starts at t=0::

        t=0   put a=1                a expires at 10
        t=4   put b=2, ttl=3         b expires at 7
        t=6   get b  -> 2            hit
        t=7   get b  -> None         miss, expirations=1  (boundary!)
        t=8   put a=11               a's TTL restarts: expires at 18
        t=9   put c=3                room after b expired: no eviction
        t=12  put d=4                full, nothing expired -> evict LRU
                                     (a, used at 8) evictions=1
        t=17  len(cache) -> 2        c and d expire at 19 and 22
        t=19  "c" in cache -> False  len(cache) -> 1
    """

    def __init__(
        self,
        capacity: int,
        default_ttl: Optional[float] = None,
        clock: Callable[[], float] = time.monotonic,
        on_evict: Optional[Callable[[Hashable, Any], None]] = None,
    ) -> None:
        if (default_ttl is not None and default_ttl <= 0) or capacity <= 0:
            raise ValueError(
                "Either ttl is less than 0 or capacity is less that equal to 1."
            )
        super().__init__(capacity, on_evict)
        self.ttl: Optional[float] = default_ttl
        self.clock: Callable[[], float] = clock

    def _drop_expired_ttl_keys(self) -> int:
        """
        Remove every expired entry and count each one as an expiration.

        Returns
        -------
        int
            Number of entries dropped by this call.
        """
        with self.rlock:
            cache_copy = self.cache.copy()
            stale_expirations = 0
            for k, v in cache_copy.items():
                if v[1] and v[1] <= self.clock():
                    self.cache.pop(k)
                    stale_expirations += 1
            self.cache_stats.expirations += stale_expirations
            return stale_expirations

    def put(self, key: Hashable, value: Any, ttl: Optional[float] = None) -> None:
        """
        Insert or update ``key`` with a TTL.

        Parameters
        ----------
        key : hashable
            The key to store.
        value : any
            The value to store.
        ttl : float, optional
            Seconds until expiry. ``None`` uses ``default_ttl``
            (and if that is also ``None``, the entry never expires).

        Raises
        ------
        ValueError
            If ``ttl`` is given and ``<= 0``.
        """
        if ttl is not None and ttl <= 0:
            raise ValueError("Invalid ttl value less that equal to 0.")
        with self.rlock:
            stale_expirations = 0
            if key not in self.cache and len(self.cache) >= self.capacity:
                # Expired entries free up room first; evict the LRU key only if none did.
                stale_expirations = self._drop_expired_ttl_keys()
                if stale_expirations == 0:
                    lru_evicted_key, lru_evicted_value = self.cache.popitem(last=False)
                    if self.on_evict:
                        self.on_evict(lru_evicted_key, lru_evicted_value[0])
                    self.cache_stats.evictions += 1
            # Store (value, expiry time); expiry is None when the key never expires.
            expires_at = ttl or self.ttl
            expires_at = expires_at + self.clock() if expires_at else expires_at
            self.cache[key] = (value, expires_at)
            self.cache.move_to_end(key, last=True)

    def ttl_remaining(self, key: Hashable) -> Optional[float]:
        """
        Seconds left before ``key`` expires.

        Parameters
        ----------
        key : hashable
            The key to check.

        Returns
        -------
        float or None
            Seconds left (> 0) for a live key with a TTL.
            ``None`` if the key never expires.

        Raises
        ------
        KeyError
            If the key is missing or already expired.

        Notes
        -----
        Does not change recency or stats.

        Examples
        --------
        ::

            t=0  put a, ttl=10
            t=4  ttl_remaining(a) -> 6.0
            t=10 ttl_remaining(a) -> KeyError
        """
        with self.rlock:
            if key not in self.cache:
                raise KeyError("The key is missing.")

            expires_at = self.cache[key][1]

            if expires_at is not None and expires_at <= self.clock():
                raise KeyError("The key is already expired.")

            return expires_at - self.clock() if expires_at is not None else None

    # The methods below hide expired entries, so they behave like missing keys.
    def get(self, key: Hashable, default: Any = None) -> Any:
        """
        Return the value for a live ``key`` and mark it as most recently used.

        Parameters
        ----------
        key : hashable
            The key to look up.
        default : any, default None
            Returned when the key is missing or expired.

        Returns
        -------
        any
            The stored value, or ``default`` on a miss.

        Notes
        -----
        An expired key is dropped here and counts as one miss and one
        expiration.
        """
        with self.rlock:
            hit_value = self.cache.get(key, default)

            if hit_value == default:
                self.cache_stats.misses += 1
                return default

            if hit_value != default and (
                hit_value[1] != None and hit_value[1] <= self.clock()
            ):
                # Expired: drop it now so it is counted as an expiration only once.
                self.cache.pop(key)
                self.cache_stats.misses += 1
                self.cache_stats.expirations += 1
                return default
            self.cache_stats.hits += 1
            self.cache.move_to_end(key, last=True)
            return hit_value[0]

    def delete(self, key: Hashable) -> bool:
        """
        Remove ``key`` if it is live.

        Parameters
        ----------
        key : hashable
            The key to remove.

        Returns
        -------
        bool
            ``True`` if a live key was removed, ``False`` if it was missing
            or already expired.
        """
        with self.rlock:
            # Remove the entry first; below decides if it counted as live.
            delete_key = self.cache.pop(key, None)
            # Key was not stored at all.
            if not delete_key:
                return False
            # Key was stored but already expired: count the expiration once
            # and report it as missing.
            if delete_key[1] is not None and delete_key[1] <= self.clock():
                self.cache.pop(key)
                self.cache_stats.expirations += 1
                return False
            return True

    def keys(self) -> List[Hashable]:
        """
        List the live keys from least to most recently used.

        Returns
        -------
        list
            Live keys only; expired entries are dropped first.
        """
        with self.rlock:
            _ = self._drop_expired_ttl_keys()
            return super().keys()

    def __len__(self) -> int:
        """Number of live keys; expired entries are dropped first."""
        with self.rlock:
            _ = self._drop_expired_ttl_keys()
            return super().__len__()

    def __contains__(self, key: Hashable) -> bool:
        """True if ``key`` is live. Does not change recency or hit/miss stats."""
        with self.rlock:
            if key not in self.cache:
                return False
            value = self.cache[key]
            expires_at = value[1]
            if expires_at is not None and expires_at <= self.clock():
                self.cache.pop(key)
                self.cache_stats.expirations += 1
                return False
            return True


# --------------------------------------------------------------------------- #
# LEVEL 3: LFU cache
# --------------------------------------------------------------------------- #


class LFUCache:
    """
    A fixed-size cache that evicts the Least Frequently Used key.

    Why it exists: some keys are popular for a long time (the home page,
    a celebrity's profile). LRU throws them out after one burst of other
    traffic; LFU keeps them because it counts how often each key is used.

    Parameters
    ----------
    capacity : int
        Maximum number of keys stored at once. Must be >= 1.
    on_evict : callable, optional
        Called as ``on_evict(key, value)`` on every capacity eviction.

    Raises
    ------
    ValueError
        If ``capacity < 1``.

    Notes
    -----
    Frequency of a key:

    ============================  ===================
    Call                          Frequency
    ============================  ===================
    ``put(k, v)``, k new          starts at 1
    ``put(k, v)``, k present      +1 (value replaced)
    ``get(k)``, k present         +1
    ``get(k)``, k missing         nothing
    ``k in cache``, ``keys()``    no change
    ``delete(k)``                 forgotten entirely
    ============================  ===================

    - Eviction (new key, cache full): remove the key with the **lowest
      frequency**. Tie: among those, the one **least recently used**.
    - The eviction happens *before* the new key is inserted, so the new
      key (frequency 1) is never the one evicted.
    - A deleted or evicted key that comes back starts again at 1.
    - Stats (hits, misses, evictions) work as in Level 1.

    Bad vs Good (capacity 2)::

        put a, put b, get a, get a, put c
        Bad : evicts a  (oldest key)
        Good: evicts b  (frequency 1 vs a's 3)

    Examples
    --------
    Capacity 3::

        put a, put b, put c     freq a=1 b=1 c=1
        get a, get a, get b     freq a=3 b=2 c=1
        put d                   evicts c (lowest freq)   -> a=3 b=2 d=1
        put e                   evicts d (freq 1, only one)
                                                         -> a=3 b=2 e=1
        get e                   e=2  (tie with b; b used earlier)
        put f                   evicts b: freq 2 tie, b least recent
        delete a, put a         a is back at freq 1
    """

    def __init__(
        self, capacity: int, on_evict: Optional[Callable[[Hashable, Any], None]] = None
    ) -> None:
        if capacity <= 0:
            raise ValueError("The capacity is should be greater than equal to 1.")
        self.capacity: int = capacity
        self.on_evict: Optional[Callable[[Hashable, Any], None]] = on_evict
        # Heap entries: (frequency, use counter, key). Old entries stay until popped.
        self.min_freq_key_store: List[Tuple[int, int, Hashable]] = []
        self.key_frequency_map: DefaultDict[Hashable, int] = defaultdict(int)
        # Goes up on every use, so a smaller number means used earlier (tie-break).
        self.index_counter: int = 0
        # Counter of each key's newest heap entry; older entries for the key are stale.
        self.key_last_use: Dict[Hashable, int] = {}
        self.cache: Dict[Hashable, Any] = {}
        self.cache_stats: CacheStats = CacheStats()
        self.rlock = threading.RLock()

    def get(self, key: Hashable, default: Any = None) -> Any:
        """
        Return the value for ``key`` and add 1 to its frequency.

        Parameters
        ----------
        key : hashable
            The key to look up.
        default : any, default None
            Returned when the key is not in the cache.

        Returns
        -------
        any
            The stored value, or ``default`` on a miss.
        """
        with self.rlock:
            if key not in self.cache:
                self.cache_stats.misses += 1
                return default
            hit_value = self.cache[key]

            self.key_frequency_map[key] += 1
            self.index_counter += 1
            self.key_last_use[key] = self.index_counter
            heapq.heappush(
                self.min_freq_key_store,
                (self.key_frequency_map[key], self.index_counter, key),
            )
            self.cache_stats.hits += 1
            return hit_value

    def put(self, key: Hashable, value: Any) -> None:
        """
        Insert or update ``key``.

        Parameters
        ----------
        key : hashable
            The key to store.
        value : any
            The value to store.

        Notes
        -----
        New key: frequency 1 (evict first if full). Existing key:
        value replaced and frequency +1, no eviction.
        """
        with self.rlock:
            if key not in self.cache and len(self.cache) >= self.capacity:
                # Lowest frequency first; ties go to the smallest use counter.
                _, use_counter, least_frequency_key = heapq.heappop(
                    self.min_freq_key_store
                )
                # Skip stale entries: the key was used again, deleted, or re-added since.
                while use_counter != self.key_last_use.get(least_frequency_key):
                    _, use_counter, least_frequency_key = heapq.heappop(
                        self.min_freq_key_store
                    )
                self.key_frequency_map.pop(least_frequency_key)
                self.key_last_use.pop(least_frequency_key)
                if self.on_evict:
                    self.on_evict(least_frequency_key, self.cache[least_frequency_key])
                self.cache.pop(least_frequency_key)
                self.cache_stats.evictions += 1
            # New key starts at 1; an existing key's frequency goes up by 1.
            self.key_frequency_map[key] += 1
            self.index_counter += 1
            self.key_last_use[key] = self.index_counter
            heapq.heappush(
                self.min_freq_key_store,
                (self.key_frequency_map[key], self.index_counter, key),
            )
            self.cache[key] = value

    def delete(self, key: Hashable) -> bool:
        """
        Remove ``key``.

        Parameters
        ----------
        key : hashable
            The key to remove.

        Returns
        -------
        bool
            ``True`` if it was present, ``False`` otherwise.
        """
        with self.rlock:
            if key not in self.cache:
                return False
            self.key_frequency_map.pop(key)
            self.key_last_use.pop(key)
            self.cache.pop(key)
            return True

    def frequency(self, key: Hashable) -> int:
        """
        Current use count of ``key`` (for tests and debugging).

        Parameters
        ----------
        key : hashable
            The key to check.

        Returns
        -------
        int
            Its frequency (>= 1). Does not change anything.

        Raises
        ------
        KeyError
            If the key is not stored.
        """
        with self.rlock:
            if key not in self.cache:
                raise KeyError(f"The key: {key} is not present in cache.")
            current_frequency = self.key_frequency_map[key]
            return current_frequency

    def keys(self) -> List[Hashable]:
        """
        List the stored keys.

        Returns
        -------
        list
            All stored keys. Order is not checked by the tests.
        """
        with self.rlock:
            return list(self.cache.keys())

    def stats(self) -> CacheStats:
        """Return a copy of the counters (see ``LRUCache.stats``)."""
        with self.rlock:
            return copy.deepcopy(self.cache_stats)

    def __len__(self) -> int:
        """Number of keys currently stored."""
        with self.rlock:
            return len(self.cache)

    def __contains__(self, key: Hashable) -> bool:
        """True if ``key`` is stored. Does not change frequency or stats."""
        with self.rlock:
            return True if key in self.cache else False


# --------------------------------------------------------------------------- #
# LEVEL 4: Read / write strategies
# --------------------------------------------------------------------------- #
# Who calls what: the application only talks to one of these classes,
# using read(key) and write(key, value). The class decides when to touch
# the cache and when to touch the SlowDatabase.
#
#   Strategy       read miss            write goes to                 DB writes
#   -------------  -------------------  ----------------------------  ----------------
#   CacheAside     load from DB, cache  DB, then DELETE cache entry   1 per write
#   WriteThrough   load from DB, cache  DB AND cache (both, now)      1 per write
#   WriteBack      load from DB, cache  cache only, marked "dirty"    on flush / evict
#
# Rules shared by all three:
# - A key the database doesn't have (db.get returns None) reads as None
#   and is NOT cached, so a later database write is seen right away.
# - A value stored in the cache must be returned without touching the DB.
# - If db.get raises, the error reaches the caller and nothing is cached.
# Tests: test_level4_strategies.py


class CacheAside:
    """
    Cache-aside (lazy loading): the app checks the cache, falls back to DB.

    Why it exists: the most common pattern (Redis/Memcached in front of
    a SQL database). Only data that is actually read gets cached.

    Parameters
    ----------
    db : SlowDatabase
        The source of truth.
    cache : LRUCache or TTLCache or LFUCache
        Any cache from Levels 1-3.

    Examples
    --------
    ::

        db = {u1: "Ann"}
        read u1   -> "Ann"   db.reads=1  (miss, now cached)
        read u1   -> "Ann"   db.reads=1  (hit)
        write u1 = "Bob"     db.writes=1, u1 removed from cache
        read u1   -> "Bob"   db.reads=2  (miss, cached again)
        read u9   -> None    db.reads=3  (not in DB, not cached)
        read u9   -> None    db.reads=4  (asks DB again)
    """

    def __init__(self, db: SlowDatabase, cache: Any) -> None:
        self.cache = cache
        self.db = db
        self.rlock = threading.RLock()

    def read(self, key: Hashable) -> Any:
        """
        Return the value for ``key`` from the cache, else from the DB.

        Parameters
        ----------
        key : hashable
            The key to read.

        Returns
        -------
        any
            The value, or ``None`` if the database doesn't have it.
        """
        with self.rlock:
            if key in self.cache:
                return self.cache.get(key)
            value = self.db.get(key)
            # A key the DB doesn't have is not cached, so a later DB write is seen.
            if value is not None:
                self.cache.put(key, value)
            return value

    def write(self, key: Hashable, value: Any) -> None:
        """
        Write ``value`` to the database and invalidate the cached copy.

        Parameters
        ----------
        key : hashable
            The key to write.
        value : any
            The new value.

        Notes
        -----
        After ``write``, the key is not in the cache. The next ``read``
        loads the new value from the database.
        """
        with self.rlock:
            if key in self.cache:
                self.cache.delete(key)
            self.db.put(key, value)


class WriteThrough:
    """
    Write-through: every write updates the database and the cache together.

    Why it exists: reads right after a write are hits and never stale,
    at the cost of writing to both places on every write.

    Parameters
    ----------
    db : SlowDatabase
        The source of truth.
    cache : LRUCache or TTLCache or LFUCache
        Any cache from Levels 1-3.

    Notes
    -----
    - ``read`` behaves like ``CacheAside.read``.
    - ``write`` writes the DB first, then the cache. If the DB write
      raises, the cache must be left unchanged.

    Examples
    --------
    ::

        write u1 = "Ann"    db.writes=1, cache has u1
        read u1 -> "Ann"    db.reads=0  (hit)
        write u1 = "Bob"    db.writes=2
        read u1 -> "Bob"    db.reads=0
    """

    def __init__(self, db: SlowDatabase, cache: Any) -> None:
        self.cache = cache
        self.db = db
        self.rlock = threading.RLock()

    def read(self, key: Hashable) -> Any:
        """
        Return the value for ``key`` from the cache, else from the DB.

        Parameters
        ----------
        key : hashable
            The key to read.

        Returns
        -------
        any
            The value, or ``None`` if the database doesn't have it.
        """
        with self.rlock:
            if key in self.cache:
                return self.cache.get(key)
            value = self.db.get(key)
            # A key the DB doesn't have is not cached, so a later DB write is seen.
            if value is not None:
                self.cache.put(key, value)
            return value

    def write(self, key: Hashable, value: Any) -> None:
        """
        Write ``value`` to the database and to the cache.

        Parameters
        ----------
        key : hashable
            The key to write.
        value : any
            The new value.
        """
        with self.rlock:
            # DB first: if it fails, the cache keeps the old value.
            self.db.put(key, value)
            self.cache.put(key, value)


class WriteBack:
    """
    Write-back (write-behind): writes go to the cache only; the DB later.

    Why it exists: very fast writes, and many writes to the same key
    become a single database write. The risk: unflushed data is lost if
    the cache dies.

    Parameters
    ----------
    db : SlowDatabase
        The source of truth.
    capacity : int
        Capacity of the internal ``LRUCache`` this class creates itself.

    Raises
    ------
    ValueError
        If ``capacity < 1``.

    Notes
    -----
    A key in the cache is either CLEAN (same as DB) or DIRTY (newer than DB).

    ======================  ===================================  =========
    Event                   What happens                         Key after
    ======================  ===================================  =========
    read, miss              load from DB, cache it               CLEAN
    read, hit               return cached value, no DB call      unchanged
    write                   cache only, no DB call               DIRTY
    flush()                 every DIRTY key written to DB once   CLEAN
    evicted while CLEAN     just dropped                         gone
    evicted while DIRTY     written to DB first, then dropped    gone
    ======================  ===================================  =========

    - Writing the same key many times before ``flush`` costs exactly
      one DB write (with the latest value).
    - No dirty value may ever be lost by eviction.

    Examples
    --------
    Capacity 2::

        write a=1, write a=2, write a=3   db.writes=0, dirty={a}
        flush()  -> 1                     db.writes=1, db has a=3
        flush()  -> 0                     nothing dirty
        write b=5                         dirty={b}
        read c   (DB has c=9) -> 9        cache full: [a, b] -> evicts a
                                          (clean, no DB write)
        read a   -> 3                     reload a; evicts b (dirty!)
                                          db.writes=2, db has b=5
    """

    def __init__(self, db: SlowDatabase, capacity: int) -> None:
        self.db: SlowDatabase = db
        self.rlock = threading.RLock()
        self.dirty_keys_set: Set[Hashable] = set()
        # Created last: eviction calls back into the state set up above.
        self.cache: LRUCache = LRUCache(capacity, on_evict=self._save_if_dirty)

    def _save_if_dirty(self, key: Hashable, value: Any) -> None:
        """
        Eviction hook: write an evicted key to the DB if it is dirty.

        Parameters
        ----------
        key : hashable
            The key the cache just evicted.
        value : any
            Its value at eviction time.

        Notes
        -----
        Clean keys are just dropped; the DB already has them.
        """
        with self.rlock:
            if key in self.dirty_keys_set:
                self.db.put(key, value)
                self.dirty_keys_set.discard(key)

    def read(self, key: Hashable) -> Any:
        """
        Return the value for ``key`` from the cache, else from the DB.

        Parameters
        ----------
        key : hashable
            The key to read.

        Returns
        -------
        any
            The value (the dirty one if not yet flushed), or ``None``
            if neither the cache nor the database has it.
        """
        with self.rlock:
            if key in self.cache:
                return self.cache.get(key)
            value = self.db.get(key)
            # A key the DB doesn't have is not cached, so a later DB write is seen.
            if value is not None:
                self.cache.put(key, value)
            return value

    def write(self, key: Hashable, value: Any) -> None:
        """
        Store ``value`` in the cache only and mark the key dirty.

        Parameters
        ----------
        key : hashable
            The key to write.
        value : any
            The new value.
        """
        with self.rlock:
            self.cache.put(key, value)
            self.dirty_keys_set.add(key)

    def flush(self) -> int:
        """
        Write every dirty key to the database.

        Returns
        -------
        int
            Number of keys written. ``0`` if nothing was dirty.
        """
        with self.rlock:
            key_written = 0
            for key in self.dirty_keys_set:
                self.db.put(key, self.cache.get(key))
                key_written += 1
            # Everything is in the DB now, so nothing is dirty.
            self.dirty_keys_set.clear()
            return key_written

    def dirty_keys(self) -> Set[Hashable]:
        """
        Keys changed in the cache but not yet written to the DB.

        Returns
        -------
        set
            A copy of the dirty keys.
        """
        with self.rlock:
            return self.dirty_keys_set.copy()


# --------------------------------------------------------------------------- #
# LEVEL 5: Thread safety + cache stampede
# --------------------------------------------------------------------------- #
# Part A: no new class. Make LRUCache, TTLCache and LFUCache safe when many
# threads call them at once.
#
# Example: 8 threads each do 2000 mixed get/put calls on a capacity-50 cache.
#   -> no crash, len(cache) never above 50
#   -> hits + misses == exactly the number of get calls made
#
# Part B: StampedeProtectedReader below.
# Tests: test_level5_concurrency.py


# Marks "not in the cache" so a stored None is never mistaken for a miss.
_MISSING = object()


class _Load:
    """
    One DB load in progress, shared by every thread waiting on that key.

    Attributes
    ----------
    done : threading.Event
        Set once the load has finished, with a value or an error.
    value : any
        What the DB returned.
    error : Exception or None
        What the DB raised, if anything.
    """

    def __init__(self) -> None:
        self.done = threading.Event()
        self.value: Any = None
        self.error: Optional[Exception] = None


class StampedeProtectedReader:
    """
    Cache-aside reads where concurrent misses on one key share one DB call.

    Why it exists: when a hot key is missing (just expired, or after a
    restart), thousands of requests miss at the same moment and all hit
    the database at once: a **cache stampede** (thundering herd). This
    reader lets only one of them load the key; the rest wait for it.

    Parameters
    ----------
    db : SlowDatabase
        The source of truth.
    cache : LRUCache or TTLCache or LFUCache
        A thread-safe cache from Levels 1-3.

    Notes
    -----
    ==============================================  ======================
    Situation                                       DB calls
    ==============================================  ======================
    20 threads read missing key ``k`` at once       exactly 1, all get it
    20 threads read ``k`` after it's cached         0
    5 threads read ``a`` + 5 read ``b`` at once     2, and ``a`` and ``b``
                                                    load **in parallel**
    the one DB call raises                          every waiting thread
                                                    gets an exception,
                                                    nothing cached
    next read after that failure                    tries the DB again
    ==============================================  ======================

    - Waiting threads must not block readers of *other* keys.
    - Keys missing from the DB (``None``) are returned but not cached,
      as in Level 4.

    Examples
    --------
    DB delay 0.2 s::

        t=0.00  threads 1..20 read "home"   -> one DB call starts
        t=0.20  DB returns "<html>"         -> all 20 return "<html>"
                db.reads == 1
        t=0.30  thread 21 reads "home"      -> cache hit, db.reads == 1
    """

    def __init__(self, db: SlowDatabase, cache: Any) -> None:
        self.db: SlowDatabase = db
        self.cache: Any = cache
        # Guards the in-flight table only; never held during a DB call.
        self.lock = threading.Lock()
        # key -> the load currently running for it.
        self.in_flight: Dict[Hashable, _Load] = {}

    def read(self, key: Hashable) -> Any:
        """
        Return the value for ``key``, loading it from the DB at most once
        at a time per key.

        Parameters
        ----------
        key : hashable
            The key to read.

        Returns
        -------
        any
            The value, or ``None`` if the database doesn't have it.

        Raises
        ------
        Exception
            Whatever the DB raised, for the loading thread and for every
            thread that was waiting on that same load.
        """
        value = self.cache.get(key, _MISSING)
        if value is not _MISSING:
            return value

        with self.lock:
            load = self.in_flight.get(key)
            is_leader = load is None
            if is_leader:
                # Re-check: a load for this key may have finished just now.
                if key in self.cache:
                    return self.cache.get(key)
                load = _Load()
                self.in_flight[key] = load

        if is_leader:
            try:
                load.value = self.db.get(key)
                if load.value is not None:
                    self.cache.put(key, load.value)
            except Exception as e:  # noqa: BLE001
                load.error = e
            finally:
                # Remove first so the next miss after a failure retries the DB.
                with self.lock:
                    self.in_flight.pop(key, None)
                load.done.set()
        else:
            load.done.wait()

        if load.error is not None:
            raise load.error
        return load.value


if __name__ == "__main__":
    import os
    import sys

    import pytest

    here = os.path.dirname(os.path.abspath(__file__))
    sys.exit(pytest.main([os.path.join(here, "..", "tests"), "-v"]))
