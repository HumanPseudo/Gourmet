from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db.models import QuerySet
from django.http import Http404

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


# URL kwarg -> models it can name, with the lookup to the owning tenant id.
# UUIDs are unique across models, so checking every candidate is safe.
TENANT_OWNED_KWARGS: dict[str, tuple[tuple[str, str], ...]] = {
    "order_id": (("orders.Order", "tenant_id"),),
    "item_id": (
        ("orders.OrderItem", "order__tenant_id"),
        ("inventory.InventoryItem", "tenant_id"),
    ),
    "split_id": (("orders.BillSplit", "order__tenant_id"),),
    "promotion_id": (("orders.Promotion", "tenant_id"),),
    "product_id": (("menu.Product", "tenant_id"),),
    "category_id": (("menu.Category", "tenant_id"),),
    "table_id": (("tables.Table", "tenant_id"),),
    "layout_id": (("tables.TableLayout", "tenant_id"),),
    "customer_id": (("customers.Customer", "tenant_id"),),
    "employee_id": (("payroll.Employee", "tenant_id"),),
    "entry_id": (("payroll.TimeEntry", "employee__tenant_id"),),
    "supplier_id": (("inventory.Supplier", "tenant_id"),),
    "po_id": (("inventory.PurchaseOrder", "tenant_id"),),
    "recipe_id": (("inventory.ProductRecipe", "product__tenant_id"),),
    "reservation_id": (("reservations.Reservation", "tenant_id"),),
    "role_id": (("accounts.Role", "tenant_id"),),
    "user_id": (("accounts.User", "tenant_id"),),
    "reason_id": (("inventory.WasteReason", "tenant_id"),),
    "rule_id": (("menu.CategoryAvailabilityRule", "category__tenant_id"),),
    "branch_id": (("accounts.Branch", "tenant_id"),),
}


# URL kwarg -> models it can name, with the lookup to the owning branch id. Staff
# bound to one branch get 404 on the others' rows (the scoped managers already
# hide them; this refuses before the view runs, like the tenant check).
BRANCH_OWNED_KWARGS: dict[str, tuple[tuple[str, str], ...]] = {
    "order_id": (("orders.Order", "branch_id"),),
    "item_id": (("orders.OrderItem", "order__branch_id"),),
    "split_id": (("orders.BillSplit", "order__branch_id"),),
    "table_id": (("tables.Table", "branch_id"),),
    "layout_id": (("tables.TableLayout", "branch_id"),),
    "reservation_id": (("reservations.Reservation", "branch_id"),),
    "employee_id": (("payroll.Employee", "branch_id"),),
    "entry_id": (("payroll.TimeEntry", "employee__branch_id"),),
    "branch_id": (("accounts.Branch", "pk"),),
}


def _owners_differ(
    mapping: dict[str, tuple[tuple[str, str], ...]],
    kwargs: dict[str, Any],
    owner_id: Any,
) -> bool:
    for name, value in kwargs.items():
        for label, owner_path in mapping.get(name, ()):
            model = apps.get_model(label)
            try:
                owners = list(
                    model._base_manager.filter(pk=value).values_list(
                        owner_path, flat=True
                    )[:1]
                )
            except (ValueError, ValidationError):
                continue
            if owners and owners[0] != owner_id:
                return True
    return False


def names_foreign_object(kwargs: dict[str, Any], tenant_id: Any) -> bool:
    """True if a URL kwarg points at an object the tenant does not own.

    Rows without a tenant count as foreign too: a restaurant's staff never
    works on legacy single-tenant data. Superusers skip this check upstream.
    """
    return _owners_differ(TENANT_OWNED_KWARGS, kwargs, tenant_id)


# Tenant-scoped models whose rows may legitimately have no tenant.
TENANTLESS_ALLOWED = {
    "accounts.AuditLog",  # platform and login events
    "menu.ProductTag",  # platform-wide badge catalog, managed by the superadmin
}


def tenant_scoped_models() -> list[Any]:
    return [
        m
        for m in apps.get_models()
        if any(f.name == "tenant" for f in m._meta.fields)
        and m._meta.label not in TENANTLESS_ALLOWED
    ]


def tenantless_queryset(model: Any) -> QuerySet:
    qs = model._base_manager.filter(tenant__isnull=True)
    if model._meta.label == "accounts.User":
        qs = qs.filter(is_superuser=False)
    return qs


def guard_tenant_kwargs(user: Any, kwargs: dict[str, Any]) -> None:
    """Raise Http404 when a scoped user names another tenant's object."""
    if user is None or getattr(user, "is_superuser", False):
        return
    tenant_id = getattr(user, "tenant_id", None)
    if tenant_id is not None and names_foreign_object(kwargs, tenant_id):
        raise Http404
    branch_id = getattr(user, "branch_id", None)
    if branch_id is not None and _owners_differ(BRANCH_OWNED_KWARGS, kwargs, branch_id):
        raise Http404


def is_anonymous_unscoped(request) -> bool:
    """Public request with no tenant from host or user: must see nothing."""
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return False
    return getattr(request, "tenant", None) is None
