from __future__ import annotations

from django.conf import settings


def client_ip(request) -> str:
    """Client IP, trusting only the configured number of reverse proxies.

    Each trusted proxy appends the address it received the request from, so the
    real client is ``TRUSTED_PROXY_HOPS`` entries from the right. Anything to the
    left of that was written by the client and is ignored.
    """
    remote = request.META.get("REMOTE_ADDR", "") or ""
    hops = getattr(settings, "TRUSTED_PROXY_HOPS", 0)
    if hops <= 0:
        return remote
    forwarded = [
        part.strip()
        for part in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
        if part.strip()
    ]
    if len(forwarded) < hops:
        return remote
    return forwarded[-hops]
