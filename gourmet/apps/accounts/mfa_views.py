"""Enrolment and verification of the superuser second factor."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import lockout, mfa
from .audit import log_audit
from .models import AuthToken, MFADevice, MFARecoveryCode, User

SESSION_OK = "mfa_ok"
SESSION_PENDING_SECRET = "mfa_pending_secret"
# Reachable before the second factor: the MFA pages, logout, static and probes.
OPEN_PREFIXES = ("/accounts/mfa/", "/accounts/logout/", "/static/", "/-/", "/api/")


def mfa_required(user: Any) -> bool:
    return bool(
        settings.MFA_SUPERUSER
        and getattr(user, "is_authenticated", False)
        and user.is_superuser
    )


def confirmed_device(user: User) -> MFADevice | None:
    return MFADevice.objects.filter(user=user, confirmed_at__isnull=False).first()


class SuperuserMFAMiddleware:
    """A superuser session is limited to the MFA pages until a code is entered.

    Covers the POS, the platform pages and the Django admin alike. The API is
    token-based and checks the code when the token is issued.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        user = getattr(request, "user", None)
        if (
            mfa_required(user)
            and not request.session.get(SESSION_OK)
            and not request.path.startswith(OPEN_PREFIXES)
        ):
            target = "mfa_verify" if confirmed_device(user) else "mfa_setup"  # type: ignore[arg-type]
            return redirect(f"{reverse(target)}?next={request.get_full_path()}")
        return self.get_response(request)


def check_code(user: User, code: str, request: HttpRequest | None) -> bool:
    """TOTP or unused recovery code, with lockout and replay protection."""
    key = f"mfa:{user.email}"
    if lockout.is_locked(key, request):
        return False
    with transaction.atomic():
        device = (
            MFADevice.objects.select_for_update()
            .filter(user=user, confirmed_at__isnull=False)
            .first()
        )
        ok = False
        if device is not None:
            step = mfa.match_step(device.secret, code, device.last_step)
            if step is not None:
                device.last_step = step
                device.save(update_fields=["last_step"])
                ok = True
        if not ok:
            used = MFARecoveryCode.objects.filter(
                user=user, code_hash=mfa.hash_recovery(code), used_at__isnull=True
            ).update(used_at=timezone.now())
            ok = used == 1
            if ok and request is not None:
                log_audit(request, "mfa.recovery_code_used", user.email)
    if ok:
        lockout.reset(key, request)
    else:
        lockout.register_failure(key, request)
    return ok


def _next(request: HttpRequest) -> str:
    target = request.POST.get("next") or request.GET.get("next") or "/"
    return target if target.startswith("/") and not target.startswith("//") else "/"


def _passed(request: HttpRequest) -> None:
    request.session.cycle_key()
    request.session[SESSION_OK] = True


@login_required
def mfa_verify(request: HttpRequest) -> HttpResponse:
    user = request.user
    if not mfa_required(user) or request.session.get(SESSION_OK):
        return redirect(_next(request))
    if confirmed_device(user) is None:  # type: ignore[arg-type]
        return redirect("mfa_setup")
    error = ""
    if request.method == "POST":
        if lockout.is_locked(f"mfa:{user.email}", request):  # type: ignore[union-attr]
            error = "Demasiados intentos fallidos. Intenta de nuevo en 15 minutos."
        elif check_code(user, request.POST.get("code", ""), request):  # type: ignore[arg-type]
            _passed(request)
            log_audit(request, "mfa.verified", user.email)  # type: ignore[union-attr]
            return redirect(_next(request))
        else:
            error = "Código incorrecto o ya usado."
    return render(
        request,
        "registration/mfa_verify.html",
        {"error": error, "next": _next(request)},
    )


@login_required
def mfa_setup(request: HttpRequest) -> HttpResponse:
    user: User = request.user  # type: ignore[assignment]
    if not user.is_superuser:
        return redirect("/")
    # Changing the authenticator of an enrolled account needs its current code.
    if confirmed_device(user) and not request.session.get(SESSION_OK):
        return redirect("mfa_verify")
    secret = request.session.get(SESSION_PENDING_SECRET) or mfa.new_secret()
    request.session[SESSION_PENDING_SECRET] = secret
    error = ""
    if request.method == "POST":
        step = mfa.match_step(secret, request.POST.get("code", ""))
        if step is None:
            error = (
                "El código no coincide. Revisa la hora del teléfono e intenta de nuevo."
            )
        else:
            codes = mfa.new_recovery_codes()
            with transaction.atomic():
                MFADevice.objects.update_or_create(
                    user=user,
                    defaults={
                        "secret": secret,
                        "confirmed_at": timezone.now(),
                        "last_step": step,
                    },
                )
                MFARecoveryCode.objects.filter(user=user).delete()
                MFARecoveryCode.objects.bulk_create(
                    MFARecoveryCode(user=user, code_hash=mfa.hash_recovery(c))
                    for c in codes
                )
                # Tokens issued without the second factor stop working.
                AuthToken.objects.filter(user=user).delete()
            del request.session[SESSION_PENDING_SECRET]
            _passed(request)
            log_audit(request, "mfa.enrolled", user.email)
            return render(
                request,
                "registration/mfa_codes.html",
                {"codes": codes, "next": _next(request)},
            )
    uri = mfa.otpauth_uri(secret, user.email)
    return render(
        request,
        "registration/mfa_setup.html",
        {
            "qr_svg": mfa.qr_svg(uri),
            "secret": " ".join(secret[i : i + 4] for i in range(0, len(secret), 4)),
            "error": error,
            "next": _next(request),
        },
    )
