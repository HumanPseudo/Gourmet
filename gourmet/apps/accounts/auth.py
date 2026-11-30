import functools
from typing import Any

from django.http import HttpRequest
from django.shortcuts import redirect, render
from ninja.errors import HttpError
from ninja.security import HttpBearer

from .models import AuthToken
from .tenancy import tenant_has_module


class TokenAuth(HttpBearer):
    def authenticate(self, request: HttpRequest, token: str) -> Any:
        try:
            user = (
                AuthToken.objects.select_related("user", "user__tenant", "user__role")
                .get(key=token)
                .user
            )
        except AuthToken.DoesNotExist:
            return None
        if not user.is_active:
            return None
        request.tenant = getattr(user, "tenant", None)
        return user


class AdminTokenAuth(TokenAuth):
    def authenticate(self, request: HttpRequest, token: str) -> Any:
        user = super().authenticate(request, token)
        if user is not None and not user.is_staff:
            raise HttpError(403, "Admin access required")
        return user


class PlatformSuperAdminAuth(TokenAuth):
    def authenticate(self, request: HttpRequest, token: str) -> Any:
        user = super().authenticate(request, token)
        if user is not None and not user.is_superuser:
            raise HttpError(403, "Superadmin access required")
        return user


class RoleTokenAuth(TokenAuth):
    def __init__(self, *roles: str) -> None:
        self.roles = roles

    def authenticate(self, request: HttpRequest, token: str) -> Any:
        user = super().authenticate(request, token)
        if user and not user.is_superuser and self.roles:
            if not (user.is_staff and user.role and user.role.name in self.roles):
                raise HttpError(403, "Role required")
        return user


def role_required(*roles: str, module: str | None = None):
    def decorator(view):
        @functools.wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("login")
            user = request.user
            if user.is_superuser:
                return view(request, *args, **kwargs)
            tenant = getattr(request, "tenant", None) or getattr(user, "tenant", None)
            if tenant is not None and not tenant.is_active:
                return render(request, "errors/403.html", status=403)
            if module and not tenant_has_module(tenant, module):
                return render(request, "errors/403.html", status=403)
            if user.is_staff and (
                not roles or (user.role and user.role.name in roles)
            ):
                return view(request, *args, **kwargs)
            return render(request, "errors/403.html", status=403)

        return wrapper

    return decorator
