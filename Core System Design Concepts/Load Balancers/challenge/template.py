"""
Load Balancer Challenge (empty template)
========================================

This is the clean starting point. Don't edit it: copy it to
``solution.py`` (same folder) and write your code there.

The tests in ``../tests`` check ``solution.py``. From that folder:

    pytest test_level1_round_robin.py -v   (one level)
    pytest -v                              (everything)

Standard library only.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, List, Optional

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
        # TODO: set up whatever state you need (registry, lock, ...).
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError

    def healthy_backends(self) -> List[Backend]:
        """
        List the backends that can currently receive requests.

        Returns
        -------
        list of Backend
            Healthy backends in the order they were added. A new list
            each call, so the caller may modify it freely.
        """
        # TODO
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError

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
        # TODO: any extra state.

    def _select(self, client_key: Optional[str]) -> Backend:
        # TODO
        raise NotImplementedError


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
        # TODO: any extra per-backend state.

    def _select(self, client_key: Optional[str]) -> Backend:
        # TODO
        raise NotImplementedError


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
        # TODO
        raise NotImplementedError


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
    - The ring is a circle: past the last point, continue from the first.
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
        # TODO: ring data structure.

    # TODO: when backends are added or removed, the ring must change too.
    #       Override add_backend / remove_backend for that, and reuse the
    #       parent's versions for the normal bookkeeping.

    def _select(self, client_key: Optional[str]) -> Backend:
        # TODO
        raise NotImplementedError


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
        # TODO
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError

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
        # TODO
        raise NotImplementedError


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
