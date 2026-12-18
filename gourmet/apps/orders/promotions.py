"""Promotion rules: when a promotion applies and how much it discounts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from django.utils import timezone

from gourmet.apps.customers.services import visit_count

from .models import Promotion

CENT = Decimal("0.01")


def is_active_at(promo: Promotion, when: datetime) -> bool:
    local = timezone.localtime(when)
    if not promo.is_active:
        return False
    if promo.max_uses is not None and promo.uses >= promo.max_uses:
        return False
    if promo.valid_from and local.date() < promo.valid_from:
        return False
    if promo.valid_until and local.date() > promo.valid_until:
        return False
    if promo.weekdays and str(local.weekday()) not in promo.weekdays:
        return False
    if promo.start_time and promo.end_time:
        now = local.time()
        if promo.start_time <= promo.end_time:
            if not promo.start_time <= now < promo.end_time:
                return False
        elif promo.end_time <= now < promo.start_time:  # crosses midnight
            return False
    return True


def discount_for(promo: Promotion, lines: list[tuple[Any, Decimal]]) -> Decimal:
    """Discount on ``lines`` (item, net line total) for one promotion."""
    if promo.category_id:
        base = sum(
            (
                total
                for item, total in lines
                if item.product and item.product.category_id == promo.category_id
            ),
            Decimal("0"),
        )
    else:
        base = sum((total for _, total in lines), Decimal("0"))
    if base <= 0:
        return Decimal("0")
    if promo.kind == Promotion.Kind.PERCENT:
        amount = base * min(promo.value, Decimal("100")) / Decimal("100")
    else:
        amount = min(promo.value, base)
    return amount.quantize(CENT)


def _scoped(tenant):
    qs = Promotion.objects.filter(is_active=True)
    return qs.filter(tenant=tenant) if tenant is not None else qs


def find_coupon(code: str, tenant, when: datetime | None = None) -> Promotion | None:
    code = code.strip()
    if not code:
        return None
    when = when or timezone.now()
    promo = _scoped(tenant).filter(code__iexact=code).first()
    return promo if promo and is_active_at(promo, when) else None


def best_promotion(
    order, lines: list[tuple[Any, Decimal]], when: datetime | None = None
) -> tuple[Promotion | None, Decimal]:
    """Largest single discount among automatic promos and the order's coupon.

    Automatic promotions (happy hour, weekday) are judged by when the order was
    opened, so the total does not change if it is paid after the window ends.
    A coupon is judged now, when it is being redeemed.
    """
    opened = when or order.created_at or timezone.now()
    candidates = [(promo, opened) for promo in _scoped(order.tenant).filter(code="")]
    if order.coupon_code:
        coupon = find_coupon(order.coupon_code, order.tenant)
        if coupon:
            candidates.append((coupon, timezone.now()))
    best: tuple[Promotion | None, Decimal] = (None, Decimal("0"))
    visits: int | None = None
    for promo, at in candidates:
        if promo.min_visits:
            if visits is None:
                visits = visit_count(order.customer)
            if visits < promo.min_visits:
                continue
        if promo.tenant_id and promo.tenant_id != order.tenant_id:
            continue
        if not is_active_at(promo, at):
            continue
        amount = discount_for(promo, lines)
        if amount > best[1]:
            best = (promo, amount)
    return best
