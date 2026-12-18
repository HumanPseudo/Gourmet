"""Record authentication events in the audit log (ISO/IEC 27001 A.8.15)."""

from __future__ import annotations

from django.contrib.auth.signals import (
    user_logged_in,
    user_logged_out,
    user_login_failed,
)
from django.dispatch import receiver

from .audit import log_audit


@receiver(user_logged_in)
def _on_login(sender, request, user, **kwargs):
    if request is not None:
        log_audit(request, "auth.login", user.email)


@receiver(user_logged_out)
def _on_logout(sender, request, user, **kwargs):
    if request is not None and user is not None:
        log_audit(request, "auth.logout", user.email)


@receiver(user_login_failed)
def _on_login_failed(sender, credentials, request=None, **kwargs):
    if request is not None:
        email = credentials.get("email") or credentials.get("username") or ""
        log_audit(request, "auth.login_failed", email)
