"""Throttle repeated failed logins (NIST SP 800-63B §5.2.2)."""

from __future__ import annotations

import hashlib

from django.core.cache import cache
from django.http import HttpRequest

from .net import client_ip

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60


def _key(email: str, request: HttpRequest | None) -> str:
    ip = client_ip(request) if request is not None else ""
    raw = f"{email.strip().lower()}|{ip}".encode()
    return "login-fail:" + hashlib.sha256(raw).hexdigest()


def is_locked(email: str, request: HttpRequest | None) -> bool:
    return cache.get(_key(email, request), 0) >= MAX_FAILURES


def register_failure(email: str, request: HttpRequest | None) -> None:
    key = _key(email, request)
    cache.add(key, 0, WINDOW_SECONDS)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, WINDOW_SECONDS)


def reset(email: str, request: HttpRequest | None) -> None:
    cache.delete(_key(email, request))
