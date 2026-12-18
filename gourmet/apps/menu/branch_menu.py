"""One shared menu, with each branch's own availability and price.

A product a branch turned off is hidden from its menus and refused when added to
one of its orders; a branch price replaces the company price there (option
surcharges still add on top). ``branch=None`` (single-restaurant mode, platform
views) means the company menu as is.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db.models import Exists, OuterRef, QuerySet, Subquery

from .models import BranchProduct, Product


def for_branch(qs: QuerySet[Product], branch: Any) -> QuerySet[Product]:
    """Drop products the branch does not sell; annotate its price (``shown_price``)."""
    if branch is None:
        return qs
    settings = BranchProduct.objects.filter(product=OuterRef("pk"), branch=branch)
    return qs.annotate(
        branch_price=Subquery(settings.values("price")[:1]),
    ).exclude(Exists(settings.filter(is_available=False)))


def setting(product: Product, branch: Any) -> BranchProduct | None:
    if branch is None:
        return None
    return BranchProduct.objects.filter(product=product, branch=branch).first()


def price_for(product: Product, branch: Any) -> Decimal:
    row = setting(product, branch)
    return row.price if row is not None and row.price is not None else product.price


def sold_in(product: Product, branch: Any) -> bool:
    row = setting(product, branch)
    return product.is_available and (row is None or row.is_available)
