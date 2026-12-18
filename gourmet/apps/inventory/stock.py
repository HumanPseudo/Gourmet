"""Stock per branch: the item catalog is the company's, the quantities are not.

Every read and write of stock goes through here, so the branch is always
explicit: the order's branch when cooking, the purchase order's when receiving,
the request's active branch on inventory pages.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import DecimalField, F, OuterRef, QuerySet, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from gourmet.apps.accounts.branches import active_branch

from .models import BranchStock, InventoryItem, InventoryMovement

ZERO = Decimal("0.000")


def branch_for(tenant: Any) -> Any:
    """Branch whose stock a page shows: the active one, else the company's first.

    ``None`` only for items without a company (single-restaurant mode).
    """
    branch = active_branch()
    tenant_id = getattr(tenant, "pk", tenant)
    if branch is not None and (tenant_id is None or branch.tenant_id == tenant_id):
        return branch
    if tenant_id is None:
        return None
    from gourmet.apps.accounts.models import Branch

    return Branch.default_for(tenant_id)


def _level_filter(branch: Any) -> dict[str, Any]:
    return {"branch": branch} if branch is not None else {"branch__isnull": True}


def with_stock(qs: QuerySet[InventoryItem], branch: Any) -> QuerySet[InventoryItem]:
    """Annotate ``stock`` and ``min_stock`` of ``branch`` (0 if never stocked)."""
    levels = BranchStock.objects.filter(item=OuterRef("pk"), **_level_filter(branch))
    field = DecimalField(max_digits=10, decimal_places=3)
    return qs.annotate(
        stock=Coalesce(
            Subquery(levels.values("stock")[:1]), Value(ZERO), output_field=field
        ),
        min_stock=Coalesce(
            Subquery(levels.values("min_stock")[:1]), Value(ZERO), output_field=field
        ),
    )


def low_stock(qs: QuerySet[InventoryItem], branch: Any) -> QuerySet[InventoryItem]:
    return with_stock(qs, branch).filter(stock__lte=F("min_stock"))  # type: ignore[misc]  # annotated above


def level(item: InventoryItem, branch: Any) -> BranchStock:
    found = BranchStock.objects.filter(item=item, **_level_filter(branch)).first()
    return found or BranchStock.objects.create(item=item, branch=branch)


def stock_of(item: InventoryItem, branch: Any) -> Decimal:
    found = (
        BranchStock.objects.filter(item=item, **_level_filter(branch))
        .values_list("stock", flat=True)
        .first()
    )
    return found if found is not None else ZERO


def company_stock(item: InventoryItem) -> Decimal:
    """Total across branches (weights the average cost, which is shared)."""
    total = BranchStock.objects.filter(item=item).aggregate(s=Sum("stock"))["s"]
    return total or ZERO


def set_levels(
    item: InventoryItem,
    branch: Any,
    *,
    stock: Decimal | None = None,
    min_stock: Decimal | None = None,
) -> BranchStock:
    row = level(item, branch)
    if stock is not None:
        row.stock = stock
    if min_stock is not None:
        row.min_stock = min_stock
    row.save()
    return row


@transaction.atomic
def add(
    item: InventoryItem,
    qty: Decimal,
    branch: Any,
    reference: str,
    kind: str = InventoryMovement.Type.IN,
) -> None:
    row = level(item, branch)
    BranchStock.objects.filter(pk=row.pk).update(stock=F("stock") + qty)
    InventoryMovement.objects.create(
        item=item, type=kind, quantity=qty, reference=reference, branch=branch
    )


@transaction.atomic
def take(
    item: InventoryItem,
    qty: Decimal,
    branch: Any,
    reference: str,
    *,
    partial: bool = False,
) -> Decimal:
    """Remove ``qty`` from the branch; returns what was removed.

    Without ``partial`` nothing is removed unless all of it is there (cooking:
    the kitchen is warned instead). With it, removes up to what there is.
    """
    row = BranchStock.objects.select_for_update().get(pk=level(item, branch).pk)
    removed = min(qty, max(row.stock, ZERO)) if partial else qty
    if removed <= 0 or (not partial and row.stock < qty):
        return ZERO
    BranchStock.objects.filter(pk=row.pk).update(stock=F("stock") - removed)
    InventoryMovement.objects.create(
        item=item,
        type=InventoryMovement.Type.OUT,
        quantity=removed,
        reference=reference,
        branch=branch,
    )
    return removed


@transaction.atomic
def transfer(item: InventoryItem, qty: Decimal, source: Any, target: Any) -> None:
    """Move goods between two branches of the same company."""
    if source is None or target is None or source.pk == target.pk:
        raise ValueError("Elige otra sucursal de destino")
    if source.tenant_id != target.tenant_id or item.tenant_id != source.tenant_id:
        raise ValueError("Sucursal de destino inválida")
    if qty <= 0:
        raise ValueError("La cantidad debe ser mayor a cero")
    if not take(item, qty, source, f"traslado:a {target.name}"[:100]):
        have = stock_of(item, source)
        raise ValueError(
            f"{source.name} solo tiene {have:g} {item.unit} de {item.name}"
        )
    add(item, qty, target, f"traslado:de {source.name}"[:100])
