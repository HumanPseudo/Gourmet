from __future__ import annotations

from collections.abc import Iterable

from django.db.models import QuerySet

from .models import Tenant, TenantModule

MODULE_REGISTRY = TenantModule.MODULE_REGISTRY
MODULE_KEYS = TenantModule.module_keys()


def get_tenant(request):
    return getattr(request, "tenant", None)


def current_tenant(request):
    """Tenant that scopes this request's data; ``None`` means unscoped.

    Superusers are unscoped. Everyone else is bound to their own tenant first,
    so a host or header can never move a staff user into another tenant.
    Works for Django views (``request.user``) and Ninja APIs (``request.auth``).
    """
    user = getattr(request, "auth", None) or getattr(request, "user", None)
    if user is not None and getattr(user, "is_superuser", False):
        return None
    return getattr(user, "tenant", None) or getattr(request, "tenant", None)


def tenant_queryset(qs: QuerySet, request, field: str = "tenant") -> QuerySet:
    tenant = get_tenant(request)
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.is_superuser:
        return qs if tenant is None else qs.filter(**{field: tenant})
    if tenant is None:
        return qs.none()
    return qs.filter(**{field: tenant})


def tenant_has_module(tenant: Tenant | None, module: str) -> bool:
    if tenant is None:
        return True
    obj = TenantModule.objects.filter(tenant=tenant, module=module).first()
    return True if obj is None else obj.enabled


def ensure_tenant_modules(tenant: Tenant, modules: Iterable[str] | None = None) -> None:
    for module in modules or MODULE_KEYS:
        TenantModule.objects.get_or_create(
            tenant=tenant, module=module, defaults={"enabled": True}
        )


def tenant_module_map(tenant: Tenant | None) -> dict[str, bool]:
    if tenant is None:
        return dict.fromkeys(MODULE_KEYS, True)
    ensure_tenant_modules(tenant)
    rows = TenantModule.objects.filter(tenant=tenant)
    existing = {r.module: r.enabled for r in rows}
    return {k: existing.get(k, True) for k in MODULE_KEYS}
