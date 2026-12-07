"""
Load Balancer Challenge (my solution)
====================================

Tests live in ../tests and check this file. Run:

    python solution.py                                  (from this folder: all tests)
    pytest ../tests -v                                  (same)
    pytest ../tests/test_level1_round_robin.py -v       (one level)

Standard library only.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, List, Optional
from collections import OrderedDict, defaultdict
from hashlib import md5
from threading import RLock

# --------------------------------------------------------------------------- #
# Provided data types (do not change the fields)
# --------------------------------------------------------------------------- #


@dataclass
class Backend:
    """
    A single server behind the load balancer.

    Attributes
    ----------
    id : str
        Unique name of the backend, e.g. ``"a"``.
    weight : int, default 1
        Relative capacity. Must be > 0. Only used by weighted strategies.
    healthy : bool, default True
        Unhealthy backends never receive requests.
    active_connections : int, default 0
        Requests currently in progress on this backend. Never negative.
    """

    id: str
    weight: int = 1
    healthy: bool = True
    active_connections: int = 0


class NoHealthyBackendError(Exception):
    """Raised when a request cannot be routed because no healthy backend exists."""


# --------------------------------------------------------------------------- #
# LEVEL 1: Backend registry + Round Robin
# --------------------------------------------------------------------------- #


class BaseLoadBalancer(ABC):
    """
    Parent class shared by every strategy. It keeps the list of backends.

    Subclasses only decide WHICH backend gets the next request, by
    implementing ``_select``.

    Notes
    -----
    - Remember the order backends were added in. Later levels use that
      order to break ties.
    - A request's life: ``get_backend()`` -> (request runs) -> ``release()``.
      ``get_backend()`` adds 1 to the chosen backend's
      ``active_connections``; ``release()`` subtracts 1.
    """

    def __init__(self) -> None:
        # Backend id -> Backend, in insertion order.
        self.backends: OrderedDict[str, Backend] = OrderedDict()
        # Snapshot of healthy backends, refreshed by get_backend() for _select().
        self.healthy_backends_list: list[Backend] = []
        # One lock per balancer, guarding all state above (and in subclasses).
        # RLock, not Lock: locked methods call other locked methods
        # (get_backend -> healthy_backends, subclass add -> super().add).
        self.lock = RLock()

    # ------------------- common function for use -------------------------- #
    def _calculate_hash(self, backend_key: str) -> int:
        """
        Turn a string into a ring position.

        Parameters
        ----------
        backend_key : str
            A virtual node name (e.g. ``"a-7"``) or a client key.

        Returns
        -------
        int
            The same number for the same input, in every process.

        Notes
        -----
        Uses md5 instead of the built-in ``hash()``, which is randomized
        per process.
        """
        return int(str(int(md5(backend_key.encode()).hexdigest(), 16))[:10]) % 2**32

    # ---- registry ---------------------------------------------------------

    def add_backend(self, backend: Backend) -> None:
        """
        Register a backend.

        Parameters
        ----------
        backend : Backend
            The backend to add. Its id must not already be registered.

        Raises
        ------
        ValueError
            If a backend with the same id already exists, or if
            ``backend.weight <= 0``.
        """
        # Check-then-add: without the lock, two threads could both pass the
        # duplicate check and add the same id.
        with self.lock:
            if backend.id in self.backends:
                raise ValueError(f"Backend with id: {backend.id} already exist.")
            if backend.weight <= 0:
                raise ValueError("Backend weight is less than equal to 0.")
            self.backends[backend.id] = backend

    def remove_backend(self, backend_id: str) -> None:
        """
        Remove a backend completely.

        Parameters
        ----------
        backend_id : str
            Id of the backend to remove.

        Raises
        ------
        KeyError
            If no backend has this id.

        Notes
        -----
        The remaining backends must stay fair afterwards.

        Examples
        --------
        a, b, c, d are serving and b is removed partway through. From then
        on a, c and d each get an equal share.
        """
        # Changes the dict other threads may be looping over.
        with self.lock:
            backend = self.backends.pop(backend_id, None)
            if not backend:
                raise KeyError(f"Backend with id: {backend_id} does not exist.")

    def mark_unhealthy(self, backend_id: str) -> None:
        """
        Stop routing requests to this backend.

        Parameters
        ----------
        backend_id : str
            Id of the backend.

        Raises
        ------
        KeyError
            If no backend has this id.
        """
        # Health must not flip halfway through another thread's selection.
        with self.lock:
            try:
                backend = self.backends[backend_id]
                backend.healthy = False
                self.backends[backend_id] = backend
            except:
                raise KeyError(f"Backend with id: {backend_id} does not exist.")

    def mark_healthy(self, backend_id: str) -> None:
        """
        Resume routing requests to this backend.

        Parameters
        ----------
        backend_id : str
            Id of the backend.

        Raises
        ------
        KeyError
            If no backend has this id.
        """
        with self.lock:
            try:
                backend = self.backends[backend_id]
                backend.healthy = True
                self.backends[backend_id] = backend
            except:
                raise KeyError(f"Backend with id: {backend_id} does not exist.")

    def healthy_backends(self) -> List[Backend]:
        """
        List the backends that can currently receive requests.

        Returns
        -------
        list of Backend
            Healthy backends in the order they were added. A new list
            each call, so the caller may modify it freely.
        """
        # Looping while another thread removes a backend would raise
        # "OrderedDict mutated during iteration".
        with self.lock:
            healthy_backends_list = []
            for _, backend in self.backends.items():
                if backend.healthy:
                    healthy_backends_list.append(backend)
            return healthy_backends_list

    # ---- routing ----------------------------------------------------------

    def get_backend(self, client_key: Optional[str] = None) -> Backend:
        """
        Pick the backend for one incoming request.

        Asks ``_select(client_key)`` which backend to use, adds 1 to its
        ``active_connections``, and returns it.

        Parameters
        ----------
        client_key : str, optional
            Identifies the client. Only used by key-based strategies
            (Level 3); others ignore it.

        Returns
        -------
        Backend
            The chosen healthy backend.

        Raises
        ------
        NoHealthyBackendError
            If there is no healthy backend at all.

        Notes
        -----
        (Level 5) Many threads may call this at the same time.
        """
        # The whole request is one unit: build the healthy list, let the
        # strategy pick (moves cursor / scores), count the connection.
        # No other thread may run in between, or it could overwrite
        # healthy_backends_list or the cursor mid-way.
        with self.lock:
            self.healthy_backends_list = (
                self.healthy_backends()
            )  # re-entry: OK with RLock
            if not self.healthy_backends_list:
                raise NoHealthyBackendError("There no healthy server at this movement.")
            chosen_backend = self._select(client_key)
            chosen_backend.active_connections += 1  # read-modify-write
            self.backends[chosen_backend.id] = chosen_backend
            return chosen_backend

    def release(self, backend_id: str) -> None:
        """
        Signal that a request on this backend finished.

        Subtracts 1 from ``active_connections``, but never goes below 0.

        Parameters
        ----------
        backend_id : str
            Id of the backend that served the request.

        Raises
        ------
        KeyError
            If no backend has this id.
        """
        # "-= 1" is read-modify-write; two releases at once could lose one.
        with self.lock:
            try:
                backend = self.backends[backend_id]
                backend.active_connections -= 1 if backend.active_connections > 0 else 0
                self.backends[backend_id] = backend
            except:
                raise KeyError(f"Backend with id: {backend_id} does not exist.")

    @abstractmethod
    def _select(self, client_key: Optional[str]) -> Backend:
        """
        Choose one healthy backend. Each strategy implements this.

        Parameters
        ----------
        client_key : str or None
            Passed straight through from ``get_backend``.

        Returns
        -------
        Backend
            One healthy backend.

        Notes
        -----
        - Only called when at least one healthy backend exists.
        - Don't change ``active_connections`` here; ``get_backend()``
          already does.
        """


class RoundRobinBalancer(BaseLoadBalancer):
    """
    Take turns in the order backends were added.

    Notes
    -----
    - Unhealthy backends are skipped; they get turns again once healthy.
    - Adding or removing a backend partway through must not crash, and
      every remaining backend still gets an equal share.
    - Complexity: about O(1) per request when everything is healthy.

    Examples
    --------
    Backends a, b, c::

        requests      ->  a, b, c, a, b, c, a, ...
        b unhealthy   ->  a, c, a, c, ...
        b healthy     ->  b gets its turns back
    """

    def __init__(self) -> None:
        super().__init__()
        # Count of selections so far; -1 so the first request gets index 0.
        self.rotation_cursor: int = -1

    def _select(self, client_key: Optional[str]) -> Backend:
        """
        Return the next healthy backend in turn.

        Parameters
        ----------
        client_key : str or None
            Ignored.

        Returns
        -------
        Backend
            The healthy backend at the current rotation position.
        """
        with self.lock:
            self.rotation_cursor += 1
        return self.healthy_backends_list[
            self.rotation_cursor % len(self.healthy_backends_list)
        ]


# --------------------------------------------------------------------------- #
# LEVEL 2: Weighted Round Robin + Least Connections
# --------------------------------------------------------------------------- #


class WeightedRoundRobinBalancer(BaseLoadBalancer):
    """
    A stronger backend (bigger weight) gets more requests.

    One cycle = sum of the healthy backends' weights.

    Notes
    -----
    Rule 1 - Fair share
        In every cycle, each backend is chosen exactly ``weight`` times.
    Rule 2 - Spread out (smooth)
        Don't send all of one backend's turns in a row. Test: within each
        cycle, no backend appears more than 2 times in a row.
    Rule 3 - Unhealthy backends get nothing
        They are left out of the cycle entirely.

    Boundaries:

    - After a cycle ends, the next one simply starts over.
    - The ratio is exact only at the end of a full cycle. In between, a
      backend can be one request ahead, which is fine.
    - A run may cross from one cycle into the next. The smoothness rule is
      checked per cycle.
    - Only the ratio between weights matters, not their size: equal
      weights (2,2,2 or 10,10,10) behave like plain round robin.

    Complexity: one loop over all backends per request (O(n)) is fine.

    Examples
    --------
    Weights a=5, b=1, c=1 (cycle of 7)::

        Bad   a a a a a b c    (a gets a burst, then sits idle)
        Good  a a b a c a a    (b and c mixed in between the a's)

    Weights a=5, b=3, c=2 (cycle of 10)::

        requests 1-10  ->  a b c a a b a c b a   (5 / 3 / 2)
        request  11    ->  a                     (first of cycle 2)
        after 11 requests: a=6, b=3, c=2         (fine)

    a unhealthy, b=1, c=1::

        b, c, b, c, ...
    """

    def __init__(self) -> None:
        super().__init__()
        # Backend id -> running score ("how much this backend is owed a turn").
        self.scores: dict[str, int] = {}

    def add_backend(self, backend: Backend) -> None:
        """
        Register a backend with a starting score of 0.

        Parameters
        ----------
        backend : Backend
            The backend to add.

        Raises
        ------
        ValueError
            Same rules as ``BaseLoadBalancer.add_backend``.
        """
        # Registry + score must change together; super() re-takes the
        # same RLock, which is allowed.
        with self.lock:
            super().add_backend(backend)
            self.scores[backend.id] = 0

    def remove_backend(self, backend_id: str) -> None:
        """
        Unregister a backend and forget its score.

        Parameters
        ----------
        backend_id : str
            Id of the backend to remove.

        Raises
        ------
        KeyError
            If no backend has this id.
        """
        with self.lock:
            super().remove_backend(backend_id)
            del self.scores[backend_id]

    def _select(self, client_key: Optional[str]) -> Backend:
        """
        Pick the healthy backend that is most owed a turn.

        Parameters
        ----------
        client_key : str or None
            Ignored.

        Returns
        -------
        Backend
            The healthy backend with the highest score after this round.

        Notes
        -----
        Each request, in three steps:

        1. Every healthy backend earns points equal to its weight.
        2. The highest score wins (tie: the one added first).
        3. The winner pays the total healthy weight.

        Over one cycle every backend earns ``weight x cycle`` points and
        pays ``total x (times it won)``. Scores return to 0 only when each
        backend won exactly ``weight`` times, which is Rule 1. Because the
        winner drops far below the others, it can't win again until the
        others catch up, which is Rule 2. O(n) per request.

        Examples
        --------
        Weights a=5, b=1, c=1 (total 7)::

            request  earn ->  scores    winner  pay ->  scores
               1      5, 1, 1             a      -2, 1, 1
               2      3, 2, 2             a      -4, 2, 2
               3      1, 3, 3             b       1,-4, 3
               4      6,-3, 4             a      -1,-3, 4
               5      4,-2, 5             c       4,-2,-2
               6      9,-1,-1             a       2,-1,-1
               7      7, 0, 0             a       0, 0, 0   <- back to start
        """
        total_weight = 0
        winner: Optional[Backend] = None

        for backend in self.healthy_backends_list:
            self.scores[backend.id] += backend.weight
            total_weight += backend.weight
            # Strict ">" keeps the earliest-added backend on ties.
            if winner is None or self.scores[backend.id] > self.scores[winner.id]:
                winner = backend

        self.scores[winner.id] -= total_weight
        return winner


class LeastConnectionsBalancer(BaseLoadBalancer):
    """
    Send the request to the least busy backend: the one with the fewest
    ``active_connections``.

    Notes
    -----
    - Tie: the backend added first wins.
    - Weights are ignored here.
    - Never pick an unhealthy backend, even if it has 0 connections.

    Examples
    --------
    ::

        a=2, b=0, c=1 open connections  ->  pick b
        a=1, b=1                        ->  pick a   (tie, a added first)
    """

    def _select(self, client_key: Optional[str]) -> Backend:
        """
        Return the healthy backend with the fewest active connections.

        Parameters
        ----------
        client_key : str or None
            Ignored.

        Returns
        -------
        Backend
            Least loaded healthy backend; on a tie, the one added first.

        Notes
        -----
        Sorting is stable, so ties keep insertion order. O(n log n).
        """
        sorted_backends = list(
            sorted(
                self.healthy_backends_list,
                key=lambda backend: backend.active_connections,
            )
        )
        return sorted_backends[0]


# --------------------------------------------------------------------------- #
# LEVEL 3: Consistent hashing (sticky routing)
# --------------------------------------------------------------------------- #


class ConsistentHashBalancer(BaseLoadBalancer):
    """
    The same client always goes to the same backend ("sticky").

    Uses a consistent hash ring, where each backend sits on the ring
    ``replicas`` times (virtual nodes).

    Parameters
    ----------
    replicas : int, default 100
        Number of virtual nodes per backend.

    Raises
    ------
    ValueError
        From ``get_backend`` if ``client_key`` is None.

    Notes
    -----
    - Two separate balancers with the same backends must give the same
      answer for every key. Python's ``hash()`` changes between runs, so
      it can't be used. Pick a hash that is always the same.
    - Keys should spread fairly. With 4 backends, each gets about 25%.
    - When backends change, only a few keys move (see Examples).
    - Complexity: O(log V) per lookup, V = virtual nodes on the ring.

    Examples
    --------
    ::

        get_backend("alice")  ->  c, every time

        b removed    ->  only b's keys move; keys on a, c, d stay put
        e added      ->  some keys move, all of them TO e
                         (about 1/5 of keys with 5 backends)
        c unhealthy  ->  c's keys go elsewhere; nobody else moves
        c healthy    ->  c's keys come back; mapping same as before
    """

    def __init__(self, replicas: int = 100) -> None:
        super().__init__()
        self.replicas = replicas
        # Sorted ring positions; one entry per virtual node.
        self.positions: list[int] = []
        # Ring position -> id of the backend that owns it.
        self.ring: dict[int, str] = {}

    def find_backend_based_on_key(self, position: int) -> int:
        """
        Find where a hash lands on the ring.

        Parameters
        ----------
        position : int
            Hash of a client key.

        Returns
        -------
        int
            Index into ``self.positions`` of the first ring position
            clockwise from ``position``.

        Notes
        -----
        Binary search over the sorted positions: O(log V).
        """
        low, high = 0, len(self.positions)

        while low < high:
            mid = low + (high - low) // 2
            if self.positions[mid] <= position:
                low = mid + 1
            else:
                high = mid
        return high

    def add_backend(self, backend: Backend) -> None:
        """
        Register a backend and place its virtual nodes on the ring.

        Parameters
        ----------
        backend : Backend
            The backend to add.

        Raises
        ------
        ValueError
            Same rules as ``BaseLoadBalancer.add_backend``.

        Notes
        -----
        Adds ``replicas`` points, then re-sorts: O(V log V). Rare.
        """
        # A lookup must never see the ring half-built (points added but
        # not yet sorted), so registry + ring change as one unit.
        with self.lock:
            super().add_backend(backend)
            # Virtual nodes: hash "a-0", "a-1", ... "a-{replicas-1}".
            for i in range(self.replicas):
                position = self._calculate_hash(f"{backend.id}-{i}")
                self.positions.append(position)
                self.ring[position] = backend.id
            self.positions.sort()

    def remove_backend(self, backend_id: str) -> None:
        """
        Unregister a backend and take all its virtual nodes off the ring.

        Parameters
        ----------
        backend_id : str
            Id of the backend to remove.

        Raises
        ------
        KeyError
            If no backend has this id.

        Notes
        -----
        One pass that keeps every other backend's points: O(V). Dropping
        items keeps the list sorted, so no re-sort is needed.
        """
        # While rebuilding, self.positions is briefly empty/partial; a lookup
        # in that moment would route wrongly. Hold the lock for all of it.
        with self.lock:
            super().remove_backend(backend_id)
            old_positions = self.positions.copy()
            self.positions = []
            for position in old_positions:
                if self.ring[position] == backend_id:
                    self.ring.pop(position)
                else:
                    self.positions.append(position)

    def _select(self, client_key: Optional[str]) -> Backend:
        """
        Route a client key to its backend on the ring.

        Parameters
        ----------
        client_key : str
            Identifies the client. Required.

        Returns
        -------
        Backend
            Owner of the first healthy virtual node clockwise from the
            key's hash.

        Raises
        ------
        ValueError
            If ``client_key`` is None.
        """
        if client_key is None:
            raise ValueError("No client key is provided by user.")

        client_hash = self._calculate_hash(client_key)

        key = self.find_backend_based_on_key(client_hash)

        # Skip unhealthy owners by walking clockwise.
        for i in range(key, len(self.positions)):
            backend = self.backends.get(self.ring.get(self.positions[i]))
            if backend.healthy:
                return backend
        # If we do not get at last ring start from 0 again.
        for i in range(0, key):
            backend = self.backends.get(self.ring.get(self.positions[i]))
            if backend.healthy:
                return backend


# --------------------------------------------------------------------------- #
# LEVEL 4: Passive health tracking (circuit breaker style)
# --------------------------------------------------------------------------- #


class HealthTracker:
    """
    Automatically take a failing backend out of service, then give it
    another chance later.

    The problem it solves: without this, a crashed backend stays
    "healthy" and keeps receiving requests that all fail. Someone would
    have to call ``mark_unhealthy`` by hand. This class watches real
    request results and does it automatically (a "circuit breaker").

    Who calls what:

    - Your app calls ``record_success(id)`` or ``record_failure(id)``
      after each request finishes.
    - Something calls ``refresh()`` regularly (e.g. once a second) to
      bring backends back when their wait is over.
    - The tracker never routes requests itself. It only calls
      ``balancer.mark_unhealthy(id)`` and ``balancer.mark_healthy(id)``.

    Parameters
    ----------
    balancer : BaseLoadBalancer
        The balancer whose backends are marked healthy/unhealthy.
    failure_threshold : int, default 3
        How many failures IN A ROW take a backend out ("trip" it).
    recovery_timeout : float, default 30.0
        How many seconds a tripped backend must stay out before
        ``refresh()`` may bring it back.
    clock : callable, default time.monotonic
        Returns the current time in seconds. Always get the time by
        calling ``self.clock()``, never ``time.time()`` directly, so
        tests can fake it.

    Raises
    ------
    KeyError
        From ``record_success`` / ``record_failure`` if the id is not a
        backend registered in ``balancer``.

    Notes
    -----
    Each backend is always in one of three situations:

    ============  ==========================  =============================
    Situation     Receives requests?          What moves it on
    ============  ==========================  =============================
    NORMAL        yes                         ``failure_threshold`` failures
                                              in a row  ->  TRIPPED
    TRIPPED       no (marked unhealthy)       ``refresh()`` once
                                              ``recovery_timeout`` seconds
                                              have passed  ->  PROBATION
    PROBATION     yes (marked healthy again)  1 success  ->  NORMAL
                                              1 failure  ->  TRIPPED
    ============  ==========================  =============================

    "In a row" means consecutive: any success resets the count to 0.

    Probation exists because a backend that just came back may still be
    broken. It gets one chance instead of three, so a still-broken
    backend is caught after only one bad request.

    Examples
    --------
    One backend ``a``, failure_threshold=3, recovery_timeout=30.
    Time in seconds::

        t=0   fail             streak 1                     NORMAL
        t=1   fail             streak 2                     NORMAL
        t=2   OK               streak back to 0             NORMAL
        t=3   fail             streak 1                     NORMAL
        t=4   fail             streak 2                     NORMAL
        t=5   fail             streak 3 -> trip, a out      TRIPPED  (since t=5)
        t=20  refresh()        only 15s passed, nothing     TRIPPED
        t=35  refresh()        30s passed -> a back in      PROBATION
        t=36  fail             1 failure on probation       TRIPPED  (since t=36)
        t=50  refresh()        only 14s passed, nothing     TRIPPED
        t=66  refresh()        30s passed -> a back in      PROBATION
        t=67  OK               probation over               NORMAL
        t=68  fail             streak 1, needs 3 again      NORMAL
    """

    def __init__(
        self,
        balancer: BaseLoadBalancer,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.balancer = balancer
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.clock = clock
        # TODO: per-backend state. Look at the Notes table: for each
        #       backend, what must you remember to know which situation it
        #       is in, and when it can come back?
        self.failure_streak: dict[str, int] = defaultdict(int)
        self.track_tripped_backend_time: dict[str, float] = {}
        self.probation = set()

    def record_success(self, backend_id: str) -> None:
        """
        Report that a request on this backend succeeded.

        Parameters
        ----------
        backend_id : str
            Id of the backend.

        Raises
        ------
        KeyError
            If ``backend_id`` is not registered in the balancer.

        Notes
        -----
        ==========  =====================================================
        Situation   Effect
        ==========  =====================================================
        NORMAL      Failure streak goes back to 0.
        PROBATION   Probation ends -> NORMAL, streak 0.
        TRIPPED     Shouldn't normally happen (no traffic is sent to it).
                    Treat it like any success: streak 0. It stays
                    unhealthy until ``refresh()`` brings it back.
        ==========  =====================================================

        Never calls ``mark_healthy`` itself; only ``refresh()`` does.

        Examples
        --------
        ::

            fail, fail, record_success  ->  streak 0
            then fail, fail             ->  streak 2, still NORMAL
        """
        if backend_id not in self.balancer.backends:
            raise KeyError(
                f"The backend id {backend_id} is not registered in load balancer."
            )
        if backend_id in self.probation:
            self.probation.remove(backend_id)
        self.failure_streak.pop(backend_id, None)

    def record_failure(self, backend_id: str) -> None:
        """
        Report that a request on this backend failed.

        Parameters
        ----------
        backend_id : str
            Id of the backend.

        Raises
        ------
        KeyError
            If ``backend_id`` is not registered in the balancer.

        Notes
        -----
        "Tripping" a backend means two things:

        1. Call ``self.balancer.mark_unhealthy(backend_id)``.
        2. Remember the current time (from ``self.clock()``), so
           ``refresh()`` knows when its wait started.

        ==========  =====================================================
        Situation   Effect
        ==========  =====================================================
        NORMAL      Streak goes up by 1. If it now equals
                    ``failure_threshold`` -> trip it (TRIPPED).
        PROBATION   Trip it right away, no streak needed (TRIPPED). The
                    wait starts over from now, not from the first trip.
        TRIPPED     Already out. Don't trip again and don't restart the
                    wait.
        ==========  =====================================================

        Examples
        --------
        failure_threshold=3::

            NORMAL, streak 0 -> fail -> streak 1
            NORMAL, streak 2 -> fail -> streak 3 = threshold -> TRIPPED
            PROBATION        -> fail -> TRIPPED, wait restarts now
        """
        if backend_id not in self.balancer.backends:
            raise KeyError(
                f"The backend id {backend_id} is not registered in load balancer."
            )
        self.failure_streak[backend_id] += 1
        if self.failure_streak[backend_id] >= self.failure_threshold:
            self.balancer.mark_unhealthy(backend_id)
            self.track_tripped_backend_time[backend_id] = self.clock()
        elif backend_id in self.probation:
            self.balancer.mark_unhealthy(backend_id)
            self.track_tripped_backend_time[backend_id] = self.clock()
            self.probation.remove(backend_id)

    def refresh(self) -> None:
        """
        Bring back every tripped backend whose wait is over.

        Meant to be called regularly (e.g. once a second). Each call
        checks all TRIPPED backends; there are no arguments.

        Notes
        -----
        For each TRIPPED backend:

        - If ``now - trip_time >= recovery_timeout`` (now from
          ``self.clock()``): call ``self.balancer.mark_healthy(id)``, put
          it on PROBATION, and set its streak to 0.
        - Otherwise: do nothing; it's still waiting.

        NORMAL and PROBATION backends are left alone, however much time
        passes. Exactly ``recovery_timeout`` seconds counts as "over".

        Examples
        --------
        recovery_timeout=30, ``a`` tripped at t=5::

            refresh() at t=34   ->  29s passed, a stays out
            refresh() at t=35   ->  30s passed, a back on PROBATION
            refresh() at t=100  ->  a not tripped anymore, nothing to do
        """
        # Marking servers healthy after recovery time and setting healthy
        track_tripped_backend_time_copy = self.track_tripped_backend_time.copy()
        for tripped_b, tripped_time in track_tripped_backend_time_copy.items():
            if self.clock() - tripped_time >= self.recovery_timeout:
                self.balancer.mark_healthy(tripped_b)
                self.probation.add(tripped_b)
                self.track_tripped_backend_time.pop(tripped_b)
                self.failure_streak.pop(tripped_b, None)


# --------------------------------------------------------------------------- #
# LEVEL 5: Thread safety
# --------------------------------------------------------------------------- #
# No new class. Make Levels 1-3 work when many threads use them at once.
#
# Example: 8 threads each send 500 requests to backends a, b, c, d.
#   -> exactly 4000 requests counted, exactly 1000 per backend
#   -> no crash even if another thread adds or removes backends meanwhile
#
# Think about: what goes wrong if two threads read and update the same
# counter at the same time?
# Tests: test_level5_concurrency.py


if __name__ == "__main__":
    import os
    import sys

    import pytest

    here = os.path.dirname(os.path.abspath(__file__))
    sys.exit(pytest.main([os.path.join(here, "..", "tests"), "-v"]))
