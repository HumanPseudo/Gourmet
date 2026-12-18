"""Cache status for monitoring: /-/cache/.

Always 200: a Redis outage degrades the app (per-process limits) but does not
break it, so liveness probes must not restart healthy containers over it.
"""

from __future__ import annotations

from django.core.cache import caches
from django.http import HttpRequest, JsonResponse

from .cache import FallbackRedisCache


def cache_status(request: HttpRequest) -> JsonResponse:
    backend = caches["default"]
    if not isinstance(backend, FallbackRedisCache):
        return JsonResponse({"cache": "local"})
    return JsonResponse({"cache": "redis" if backend.ping() else "degraded"})
