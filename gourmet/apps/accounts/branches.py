"""Branch (sucursal) scoping for a company's operational data.

The company is the tenant. Inside it, tables, orders, cash closes, reservations,
the jukebox queue and employees belong to one branch. A request works on one
active branch: ``BranchScopedManager`` filters every query of those models by it,
the way a row-level security policy would, so a view cannot list or open another
branch's rows by forgetting a filter. Rows created during the request get the
active branch unless they already carry one.

Unscoped (``None``): superusers without a selected company, management commands,
public pages (they scope by table, link or token), and consolidated reports, which
opt in with :func:`all_branches`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from django.db import models

_active: ContextVar[Any] = ContextVar("gourmet_active_branch", default=None)


def active_branch() -> Any:
    """Branch that scopes the current request, or ``None`` when unscoped."""
    return _active.get()


@contextmanager
def branch_scope(branch: Any) -> Iterator[None]:
    token = _active.set(branch)
    try:
        yield
    finally:
        _active.reset(token)


def all_branches() -> Any:
    """Read every branch of the company (consolidated reports, customer history)."""
    return branch_scope(None)


def set_active_branch(branch: Any) -> None:
    """Set the scope for the rest of this context (the API auth hook uses it)."""
    _active.set(branch)


class BranchScopedManager(models.Manager):
    """Default manager that only sees the active branch's rows.

    ``path`` is a class attribute, not a constructor argument, because Django
    builds reverse related managers (``order.items``) by subclassing the default
    manager and calling it without arguments.
    """

    path = "branch"

    def get_queryset(self) -> models.QuerySet:
        qs = super().get_queryset()
        branch = _active.get()
        if branch is None:
            return qs
        return qs.filter(**{self.path: branch})


class OrderBranchManager(BranchScopedManager):
    """For rows that belong to an order (items, payments, invoices, splits)."""

    path = "order__branch"


class EmployeeBranchManager(BranchScopedManager):
    """For rows that belong to an employee (shifts, time entries)."""

    path = "employee__branch"


def assign_branch(instance: Any, *sources: str) -> None:
    """Fill ``instance.branch`` on create: from a related row, the request, or default.

    ``sources`` name related fields that already carry a branch (an order takes its
    table's). Rows without a company stay without a branch.
    """
    if instance.branch_id is not None or instance.tenant_id is None:
        return
    for name in sources:
        related = getattr(instance, name, None)
        if related is not None and related.branch_id is not None:
            instance.branch_id = related.branch_id
            return
    branch = _active.get()
    if branch is not None and branch.tenant_id == instance.tenant_id:
        instance.branch = branch
        return
    from .models import Branch

    instance.branch = Branch.default_for(instance.tenant_id)


def company_wide(func: Any) -> Any:
    """Run a view or function over every branch of the company.

    For data the company shares across branches: customers, their credit,
    loyalty and history. The tenant filter still applies.
    """
    import functools

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with all_branches():
            return func(*args, **kwargs)

    return wrapper


def create_branch(tenant: Any, name: str, address: str = "", phone: str = "") -> Any:
    """New branch with a slug unique in the company (used in public links)."""
    from django.utils.text import slugify

    from .models import Branch

    name = name.strip()[:80]
    if not name:
        raise ValueError("El nombre de la sucursal es obligatorio")
    if Branch.objects.filter(tenant=tenant, name__iexact=name).exists():
        raise ValueError(f"Ya existe la sucursal {name}")
    base = slugify(name)[:70] or "sede"
    slug, n = base, 2
    while Branch.objects.filter(tenant=tenant, slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return Branch.objects.create(
        tenant=tenant,
        name=name,
        slug=slug,
        address=address.strip()[:200],
        phone=phone.strip()[:20],
    )


def deactivate_problem(branch: Any) -> str | None:
    """Why ``branch`` cannot be turned off, or None if it can."""
    from .models import Branch

    others = Branch.objects.filter(tenant_id=branch.tenant_id, is_active=True).exclude(
        pk=branch.pk
    )
    if not others.exists():
        return "La empresa necesita al menos una sucursal activa"
    if branch.users.filter(is_active=True).exists():
        return "Hay usuarios asignados a esta sucursal: reasígnalos primero"
    return None
