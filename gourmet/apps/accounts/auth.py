import functools
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.http import Http404, HttpRequest
from django.shortcuts import redirect, render
from django.utils import timezone
from ninja.errors import HttpError
from ninja.security import HttpBearer, SessionAuth

from .branches import set_active_branch
from .models import AuthToken, Branch
from .tenancy import guard_tenant_kwargs, tenant_has_module


def api_branch(user: Any, slug: str) -> Branch | None:
    """Branch for an API token: the user's own, else ``X-Branch`` (slug), else first."""
    if user.is_superuser or user.tenant_id is None:
        return None
    if user.branch_id is not None:
        return user.branch
    if slug:
        branch = Branch.objects.filter(
            tenant_id=user.tenant_id, slug=slug, is_active=True
        ).first()
        if branch is None:
            raise HttpError(404, "Unknown branch")
        return branch
    return Branch.default_for(user.tenant_id)


class TokenAuth(HttpBearer):
    def authenticate(self, request: HttpRequest, token: str) -> Any:
        try:
            auth_token = (
                AuthToken.lookup(token)
                .select_related("user", "user__tenant", "user__role", "user__branch")
                .get()
            )
        except AuthToken.DoesNotExist:
            return None
        ttl = timedelta(hours=settings.API_TOKEN_TTL_HOURS)
        if auth_token.created < timezone.now() - ttl:
            auth_token.delete()
            return None
        user = auth_token.user
        if not user.is_active:
            return None
        setattr(request, "tenant", getattr(user, "tenant", None))  # noqa: B010
        branch = api_branch(user, request.headers.get("X-Branch", ""))
        setattr(request, "branch", branch)  # noqa: B010
        set_active_branch(branch)  # BranchMiddleware resets it after the request
        match = getattr(request, "resolver_match", None)
        if match is not None:
            try:
                guard_tenant_kwargs(user, match.kwargs)
            except Http404:
                raise HttpError(404, "Not found") from None
        return user


class StaffSessionAuth(SessionAuth):
    """Browser session (with CSRF) for staff pages calling the API."""

    def authenticate(self, request: HttpRequest, key: str | None) -> Any:
        user = super().authenticate(request, key)
        if user is None or not (user.is_staff or user.is_superuser):
            return None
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
            tenant = getattr(user, "tenant", None) or getattr(request, "tenant", None)
            if tenant is not None and not tenant.is_active:
                return render(request, "errors/403.html", status=403)
            if module and not tenant_has_module(tenant, module):
                return render(request, "errors/403.html", status=403)
            if user.is_staff and (not roles or (user.role and user.role.name in roles)):
                return view(request, *args, **kwargs)
            return render(request, "errors/403.html", status=403)

        return wrapper

    return decorator
