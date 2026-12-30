"""Phase 4.04 cache expiry, stampede coalescing, outage fallback, and recovery tests."""
import threading
import time

import pytest
from django.core.cache import cache

import common.cache as cache_mod
from common.cache import (
    cache_metrics_snapshot,
    get_or_set_cached,
    reset_cache_state,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache_and_metrics():
    cache.clear()
    reset_cache_state()
    yield
    cache.clear()
    reset_cache_state()


def test_ttl_expiry_reloads_fresh_data_and_tracks_hit_rate():
    calls = 0

    def loader():
        nonlocal calls
        calls += 1
        return {'version': calls}

    v1, h1 = get_or_set_cached('wp:v1:exp_test', ttl=1, loader=loader)
    v2, h2 = get_or_set_cached('wp:v1:exp_test', ttl=1, loader=loader)
    assert v1 == {'version': 1} and h1 is False
    assert v2 == {'version': 1} and h2 is True

    time.sleep(1.15)
    v3, h3 = get_or_set_cached('wp:v1:exp_test', ttl=1, loader=loader)
    v4, h4 = get_or_set_cached('wp:v1:exp_test', ttl=1, loader=loader)
    assert v3 == {'version': 2} and h3 is False
    assert v4 == {'version': 2} and h4 is True
    assert calls == 2

    snap = cache_metrics_snapshot()
    assert snap['hits'] == 2
    assert snap['misses'] == 2
    assert snap['lookups'] == 4
    assert snap['hit_rate'] == pytest.approx(0.5)
    assert snap['errors'] == 0


def test_concurrent_misses_coalesce_to_single_loader_call():
    barrier = threading.Barrier(10)
    calls = 0
    calls_lock = threading.Lock()
    results = []
    res_lock = threading.Lock()

    def loader():
        nonlocal calls
        time.sleep(0.08)
        with calls_lock:
            calls += 1
            return {'computed': calls}

    def worker():
        barrier.wait()
        val, hit = get_or_set_cached('wp:v1:stampede', ttl=30, loader=loader)
        with res_lock:
            results.append((val, hit))

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert len(results) == 10
    assert all(val == {'computed': 1} for val, _ in results)
    assert calls == 1

    snap = cache_metrics_snapshot()
    assert snap['misses'] == 1
    assert snap['coalesced'] == 9
    assert snap['hits'] == 9
    assert snap['hit_rate'] == pytest.approx(0.9)


def test_outage_trips_circuit_falls_open_and_recovers(monkeypatch):
    monkeypatch.setattr(cache_mod, 'RETRY_COOLDOWN_SECONDS', 0.25)

    state = {'down': True, 'backend_calls': 0, 'loader_calls': 0}
    orig_get = cache.get
    orig_set = cache.set

    def flaky_get(key, default=None):
        state['backend_calls'] += 1
        if state['down']:
            raise ConnectionError('redis unreachable')
        return orig_get(key, default)

    def flaky_set(key, value, timeout=None):
        state['backend_calls'] += 1
        if state['down']:
            raise ConnectionError('redis unreachable')
        return orig_set(key, value, timeout=timeout)

    def loader():
        state['loader_calls'] += 1
        return {'source': 'db', 'n': state['loader_calls']}

    monkeypatch.setattr(cache, 'get', flaky_get)
    monkeypatch.setattr(cache, 'set', flaky_set)

    # First call fails on Redis, opens breaker, falls back cleanly to DB.
    v1, h1 = get_or_set_cached('wp:v1:outage_key', ttl=30, loader=loader)
    assert v1 == {'source': 'db', 'n': 1} and h1 is False
    calls_after_trip = state['backend_calls']

    # Next two calls during cooldown skip dead Redis immediately (bounded latency & retries).
    v2, h2 = get_or_set_cached('wp:v1:outage_key', ttl=30, loader=loader)
    v3, h3 = get_or_set_cached('wp:v1:outage_key', ttl=30, loader=loader)
    assert v2 == {'source': 'db', 'n': 2} and h2 is False
    assert v3 == {'source': 'db', 'n': 3} and h3 is False
    assert state['backend_calls'] == calls_after_trip

    snap_down = cache_metrics_snapshot()
    assert snap_down['errors'] == 1
    assert snap_down['circuit_skips'] >= 2
    assert snap_down['fallbacks'] >= 2

    # Redis comes back online; after cooldown expires, breaker half-opens, closes, and caches.
    state['down'] = False
    time.sleep(0.3)

    v4, h4 = get_or_set_cached('wp:v1:outage_key', ttl=30, loader=loader)
    v5, h5 = get_or_set_cached('wp:v1:outage_key', ttl=30, loader=loader)
    assert v4 == {'source': 'db', 'n': 4} and h4 is False
    assert v5 == {'source': 'db', 'n': 4} and h5 is True

    snap_recovered = cache_metrics_snapshot()
    assert snap_recovered['hits'] == 1
    assert snap_recovered['hit_rate'] > 0
