"""
Shared test helpers for the caching challenge.

pytest loads this file automatically before any test_*.py file in this folder,
so every test file can use the helpers defined here.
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


def fill(cache, keys, value_of=None):
    """
    put() every character/item of `keys` in order and return the cache.

    fill(LRUCache(3), "abc")  -> a=a, b=b, c=c (value defaults to the key)
    """
    for k in keys:
        cache.put(k, value_of(k) if value_of else k)
    return cache


class EvictionLog:
    """An on_evict callback that records every (key, value) it receives."""

    def __init__(self):
        self.calls = []

    def __call__(self, key, value):
        self.calls.append((key, value))

    @property
    def keys(self):
        return [k for k, _ in self.calls]


class FakeClock:
    """
    A controllable clock for TTL tests.
    Call it to read the time; call .advance(seconds) or .set(t) to move it.
    """

    def __init__(self, start=0.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds

    def set(self, t):
        self.now = t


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
