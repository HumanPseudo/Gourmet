from __future__ import annotations

import logging
import os
from typing import Any

import pytest
from django.core.checks import run_checks
from django.test import Client, override_settings
from redis.exceptions import ConnectionError as RedisConnectionError

from gourmet import cache as cache_module
from gourmet.apps.accounts import lockout
from gourmet.cache import FallbackRedisCache, build_caches

DEAD_REDIS = "redis://127.0.0.1:1/0"  # refused at once: a real outage


class FlakyRedis:
    """Stands in for RedisCache: counts calls, raises while ``down``."""

    def __init__(self) -> None:
        self.down = True
        self.calls = 0
        self.data: dict[Any, Any] = {}

    def __getattr__(self, name: str) -> Any:
        def method(*args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            if self.down:
                raise RedisConnectionError("refused")
            if name == "get":
                return self.data.get(args[0], args[1] if len(args) > 1 else None)
            if name == "set":
                self.data[args[0]] = args[1]
            return None

        return method


def _cache(**params: Any) -> FallbackRedisCache:
    return FallbackRedisCache(DEAD_REDIS, {"KEY_PREFIX": "t", **params})


def test_build_caches() -> None:
    assert build_caches("", "p")["default"]["BACKEND"].endswith("LocMemCache")
    conf = build_caches("rediss://:secret@host:6380/0", "gourmet:production")["default"]
    assert conf["BACKEND"] == "gourmet.cache.FallbackRedisCache"
    assert conf["KEY_PREFIX"] == "gourmet:production"
    assert conf["OPTIONS"]["socket_timeout"] <= 1
    assert conf["OPTIONS"]["retry"].get_retries() == 0  # no retry storm


def test_outage_degrades_to_per_process_counters(caplog) -> None:
    backend = _cache()
    flaky = FlakyRedis()
    backend.redis = flaky  # type: ignore[assignment]
    with caplog.at_level(logging.WARNING, logger="gourmet.cache"):
        assert backend.add("k", 0, 60)
        assert backend.incr("k") == 1
        assert backend.get("k") == 1
    assert backend.degraded
    # the breaker spares the dead server: one failed call, then local only
    assert flaky.calls == 1
    assert len([r for r in caplog.records if "unavailable" in r.message]) == 1


def test_breaker_retries_redis_after_cooldown(monkeypatch) -> None:
    backend = _cache()
    flaky = FlakyRedis()
    backend.redis = flaky  # type: ignore[assignment]
    backend.get("k")
    flaky.down = False
    now = cache_module.time.monotonic()
    monkeypatch.setattr(
        cache_module.time, "monotonic", lambda: now + cache_module.BREAKER_SECONDS + 1
    )
    backend.set("k", "shared")
    assert flaky.data == {"k": "shared"}
    assert not backend.degraded


def test_missing_key_incr_is_not_an_outage() -> None:
    backend = _cache()
    backend.redis = backend.local  # type: ignore[assignment]  # healthy backend
    with pytest.raises(ValueError):
        backend.incr("missing")
    assert not backend.degraded


@pytest.mark.django_db
def test_lockout_still_works_while_redis_is_down() -> None:
    backend = _cache()
    backend.redis = FlakyRedis()  # type: ignore[assignment]
    original = lockout.cache
    lockout.cache = backend  # type: ignore[assignment]
    try:
        for _ in range(lockout.MAX_FAILURES):
            lockout.register_failure("a@x.test", None)
        assert lockout.is_locked("a@x.test", None)
    finally:
        lockout.cache = original


@pytest.mark.django_db
def test_health_reports_degraded_with_200(monkeypatch) -> None:
    client = Client()
    assert client.get("/-/cache/").json() == {"cache": "local"}
    from gourmet import health

    monkeypatch.setattr(health, "caches", {"default": _cache()})  # refused port
    response = client.get("/-/cache/")
    assert response.status_code == 200
    assert response.json() == {"cache": "degraded"}


def test_production_without_redis_warns() -> None:
    with override_settings(DJANGO_ENV="production", REDIS_URL=""):
        ids = {m.id for m in run_checks(include_deployment_checks=True)}
        assert "gourmet.W003" in ids
    with override_settings(DJANGO_ENV="production", REDIS_URL="redis://r:6379/0"):
        ids = {m.id for m in run_checks(include_deployment_checks=True)}
        assert "gourmet.W003" not in ids


REDIS_TEST_URL = os.environ.get("REDIS_TEST_URL", "")


@pytest.mark.enable_socket
@pytest.mark.skipif(not REDIS_TEST_URL, reason="set REDIS_TEST_URL to a real Redis")
def test_two_workers_share_the_lockout_counter() -> None:
    """Acceptance for the security finding: failures add up across workers."""
    worker_a = FallbackRedisCache(REDIS_TEST_URL, {"KEY_PREFIX": "accept"})
    worker_b = FallbackRedisCache(REDIS_TEST_URL, {"KEY_PREFIX": "accept"})
    worker_a.clear()
    original = lockout.cache
    try:
        for i in range(lockout.MAX_FAILURES):
            lockout.cache = worker_a if i % 2 else worker_b  # type: ignore[assignment]
            lockout.register_failure("b@x.test", None)
        lockout.cache = worker_a  # type: ignore[assignment]
        assert lockout.is_locked("b@x.test", None)
        assert not worker_a.degraded and not worker_b.degraded
    finally:
        lockout.cache = original
        worker_a.clear()
