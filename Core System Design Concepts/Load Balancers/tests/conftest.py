"""
Shared test helpers for the load balancer challenge.

pytest loads this file automatically before any test_*.py file in this folder,
so every test file can use the fixtures and helpers defined here.
"""

import importlib.util
import os
import sys
import threading

# Don't write __pycache__ folders.
sys.dont_write_bytecode = True

# Tests check YOUR code in ../challenge/solution.py (not template.py).
# Load it and register it as the `challenge` module the tests import.
_HERE = os.path.dirname(os.path.abspath(__file__))
_SOLUTION = os.path.join(_HERE, "..", "challenge", "solution.py")
_spec = importlib.util.spec_from_file_location("challenge", _SOLUTION)
_module = importlib.util.module_from_spec(_spec)
sys.modules["challenge"] = _module
_spec.loader.exec_module(_module)

# Make `from conftest import ...` work in the test files.
sys.path.insert(0, _HERE)

from challenge import Backend  # noqa: E402


def make(lb, ids="abc", weights=None):
    """
    Register one backend per character in `ids` and return the balancer.

    make(RoundRobinBalancer(), "abc")          -> backends a, b, c (weight 1)
    make(WeightedRoundRobinBalancer(), "ab", [3, 1]) -> a has weight 3, b weight 1
    """
    for i, bid in enumerate(ids):
        weight = weights[i] if weights else 1
        lb.add_backend(Backend(id=bid, weight=weight))
    return lb


def pick_ids(lb, n, key=None):
    """Send `n` requests and return the list of backend ids that served them."""
    return [lb.get_backend(key).id for _ in range(n)]


def max_run(seq):
    """Length of the longest streak of the same value. max_run('aaba') == 2."""
    best = run = 0
    prev = None
    for x in seq:
        run = run + 1 if x == prev else 1
        prev = x
        best = max(best, run)
    return best


def is_healthy(lb, backend_id):
    """True if the balancer currently routes to this backend."""
    return backend_id in [b.id for b in lb.healthy_backends()]


def mapping(lb, keys):
    """
    For consistent hashing: return {key: backend_id} for every key.
    Each request is released right away so connection counts stay at zero.
    """
    out = {}
    for k in keys:
        backend = lb.get_backend(k)
        lb.release(backend.id)
        out[k] = backend.id
    return out


def run_in_threads(targets):
    """
    Start one thread per function in `targets`, wait for all of them,
    and fail the test if any thread raised an exception.
    """
    errors = []

    def guarded(fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=guarded, args=(fn,)) for fn in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"threads raised: {errors}"


class FakeClock:
    """
    A controllable clock for health-tracker tests.
    Call it to read the time; call .advance(seconds) to move time forward.
    """

    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds
