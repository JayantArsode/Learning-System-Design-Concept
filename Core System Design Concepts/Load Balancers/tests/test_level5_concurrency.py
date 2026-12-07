"""
LEVEL 5: Thread Safety
======================

A real load balancer serves many requests at the same time. These tests fire
requests from several threads at once and check that:
  - no request is lost or double-counted,
  - the distribution stays fair,
  - changing backends while traffic flows never crashes.

Note: thread bugs are timing dependent. A pass doesn't prove the code is
correct, but a failure always means there is a bug.

Run only this level:  pytest test_level5_concurrency.py -v
"""

import threading
from collections import Counter

from challenge import Backend, ConsistentHashBalancer, RoundRobinBalancer
from conftest import make, mapping, run_in_threads

KEYS = [f"user-{i}" for i in range(200)]


def test_parallel_requests_are_counted_and_shared_fairly():
    """
    8 threads x 500 requests = 4000 over 4 backends.
    Each backend must get exactly 1000, and connection counts must add up to 4000.
    """
    lb = make(RoundRobinBalancer(), "abcd")
    totals = Counter()
    totals_lock = threading.Lock()

    def worker():
        local = Counter(lb.get_backend().id for _ in range(500))
        with totals_lock:
            totals.update(local)

    run_in_threads([worker] * 8)

    assert sum(totals.values()) == 4000
    for backend_id in "abcd":
        assert totals[backend_id] == 1000, f"{backend_id} got {totals[backend_id]}"
    assert sum(b.active_connections for b in lb.healthy_backends()) == 4000


def test_parallel_get_and_release_end_at_zero():
    """Every thread opens then closes its connections, so all counts end at 0."""
    lb = make(RoundRobinBalancer(), "abc")

    def worker():
        for _ in range(500):
            backend = lb.get_backend()
            lb.release(backend.id)

    run_in_threads([worker] * 8)
    assert all(b.active_connections == 0 for b in lb.healthy_backends())


def test_changing_backends_while_serving_traffic():
    """
    One thread keeps adding/removing backends and flipping b's health.
    Four threads keep sending requests at the same time.
    `a` and `c` are always healthy, so no thread should ever see an error.
    """
    lb = make(RoundRobinBalancer(), "abc")
    done = threading.Event()

    def churn():
        try:
            for i in range(300):
                lb.mark_unhealthy("b")
                lb.mark_healthy("b")
                lb.add_backend(Backend(id=f"temp-{i}"))
                lb.remove_backend(f"temp-{i}")
        finally:
            done.set()

    def serve():
        while not done.is_set():
            backend = lb.get_backend()
            lb.release(backend.id)

    run_in_threads([churn] + [serve] * 4)


def test_consistent_hash_gives_same_answer_from_every_thread():
    """6 threads look up the same 200 keys; all must agree with a single-thread run."""
    lb = make(ConsistentHashBalancer(), "abcd")
    expected = mapping(lb, KEYS)
    results = []

    def worker():
        results.append(mapping(lb, KEYS))

    run_in_threads([worker] * 6)
    assert all(result == expected for result in results)
