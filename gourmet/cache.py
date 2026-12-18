"""Shared cache for gunicorn workers, with a per-process fallback.

The cache backs security limits (login lockout, clock-in PIN failures, API
throttling). Per-process LocMem lets each worker count on its own, so the
limits multiply by the number of workers and reset on every deploy: Redis
shares the counters.

If Redis stops answering, the cache degrades to a per-process LocMem (the old
behaviour) instead of failing open or taking the POS down, and does not try
Redis again for ``BREAKER_SECONDS`` so a dead server never adds latency to
every request. The outage is logged and reported by ``/-/cache/``.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from django.core.cache.backends.base import DEFAULT_TIMEOUT, BaseCache
from django.core.cache.backends.locmem import LocMemCache
from django.core.cache.backends.redis import RedisCache
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

logger = logging.getLogger(__name__)

REDIS_ERRORS = (RedisConnectionError, RedisTimeoutError)
BREAKER_SECONDS = 30


def build_caches(redis_url: str, key_prefix: str) -> dict[str, dict[str, Any]]:
    """CACHES setting: Redis with fallback when a URL is configured."""
    if not redis_url:
        return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    return {
        "default": {
            "BACKEND": "gourmet.cache.FallbackRedisCache",
            "LOCATION": redis_url,  # redis:// or rediss:// (TLS), password in URL
            "KEY_PREFIX": key_prefix,
            "OPTIONS": {
                # Fail fast: one attempt, short timeouts, then the breaker.
                "socket_connect_timeout": 0.5,
                "socket_timeout": 0.5,
                "retry": Retry(NoBackoff(), 0),
            },
        }
    }


class FallbackRedisCache(BaseCache):
    """RedisCache that falls back to a local LocMemCache while Redis is down."""

    def __init__(self, server: str, params: dict[str, Any]) -> None:
        super().__init__(params)
        self.redis = RedisCache(server, params)
        local_params = {k: v for k, v in params.items() if k != "OPTIONS"}
        self.local = LocMemCache("gourmet-fallback", local_params)
        self._down_until = 0.0
        self._lock = threading.Lock()

    # --- breaker -------------------------------------------------------

    @property
    def degraded(self) -> bool:
        return time.monotonic() < self._down_until

    def _trip(self, exc: Exception) -> None:
        with self._lock:
            was_up = not self.degraded
            self._down_until = time.monotonic() + BREAKER_SECONDS
        if was_up:
            logger.warning(
                "Redis cache unavailable (%s); using per-process cache for %ss",
                exc.__class__.__name__,
                BREAKER_SECONDS,
            )

    def _call(self, method: str, *args: Any, **kwargs: Any) -> Any:
        if not self.degraded:
            try:
                return getattr(self.redis, method)(*args, **kwargs)
            except REDIS_ERRORS as exc:
                self._trip(exc)
        return getattr(self.local, method)(*args, **kwargs)

    def ping(self) -> bool:
        """Probe Redis directly (health endpoint); closes the breaker if it's back."""
        try:
            client = self.redis._cache.get_client(write=True)  # type: ignore[attr-defined]
            client.ping()
        except REDIS_ERRORS as exc:
            self._trip(exc)
            return False
        with self._lock:
            self._down_until = 0.0
        return True

    # --- cache API (BaseCache builds the rest on these) ------------------

    def add(
        self, key: Any, value: Any, timeout: Any = DEFAULT_TIMEOUT, version: Any = None
    ) -> bool:
        return self._call("add", key, value, timeout, version)

    def get(self, key: Any, default: Any = None, version: Any = None) -> Any:
        return self._call("get", key, default, version)

    def set(
        self, key: Any, value: Any, timeout: Any = DEFAULT_TIMEOUT, version: Any = None
    ) -> None:
        self._call("set", key, value, timeout, version)

    def touch(
        self, key: Any, timeout: Any = DEFAULT_TIMEOUT, version: Any = None
    ) -> bool:
        return self._call("touch", key, timeout, version)

    def delete(self, key: Any, version: Any = None) -> bool:
        return self._call("delete", key, version)

    def get_many(self, keys: Any, version: Any = None) -> dict[Any, Any]:
        return self._call("get_many", keys, version)

    def has_key(self, key: Any, version: Any = None) -> bool:
        return self._call("has_key", key, version)

    def incr(self, key: Any, delta: int = 1, version: Any = None) -> int:
        # A missing key raises ValueError from both backends: not an outage.
        return self._call("incr", key, delta, version)

    def set_many(
        self, data: Any, timeout: Any = DEFAULT_TIMEOUT, version: Any = None
    ) -> list[Any]:
        return self._call("set_many", data, timeout, version)

    def delete_many(self, keys: Any, version: Any = None) -> None:
        self._call("delete_many", keys, version)

    def clear(self) -> None:
        self._call("clear")

    def close(self, **kwargs: Any) -> None:
        self.redis.close(**kwargs)
