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


def _units(lines: list[tuple[Any, Decimal]]) -> list[tuple[Any, Decimal]]:
    """One (product, unit net price) per unit; an item may span many lines."""
    out: list[tuple[Any, Decimal]] = []
    for item, total in lines:
        qty = int(item.quantity or 0)
        if qty <= 0 or total <= 0:
            continue
        out.extend([(item.product, total / qty)] * qty)
    return out


def _matches(product: Any, product_id: Any, category_id: Any) -> bool:
    if product is None:
        return False
    if product_id:
        return product.pk == product_id
    if category_id:
        return product.category_id == category_id
    return True


def _buy_get_discount(promo: Promotion, lines: list[tuple[Any, Decimal]]) -> Decimal:
    """Each set takes the priciest buy_qty units and gives the cheapest get_qty.

    Units are consumed once, so with the same scope 2x1 on 5 units frees 2 and
    the free ones are always the cheapest.
    """
    if promo.buy_qty < 1 or promo.get_qty < 1:
        return Decimal("0")
    same_scope = not (promo.get_product_id or promo.get_category_id)
    reward_pid = promo.product_id if same_scope else promo.get_product_id
    reward_cid = promo.category_id if same_scope else promo.get_category_id
    units = _units(lines)
    pool = sorted(range(len(units)), key=lambda i: units[i][1])  # cheapest first
    buy = [
        i for i in pool if _matches(units[i][0], promo.product_id, promo.category_id)
    ]
    reward = [i for i in pool if _matches(units[i][0], reward_pid, reward_cid)]
    used: set[int] = set()
    free = Decimal("0")
    while True:
        payers = [i for i in reversed(buy) if i not in used][: promo.buy_qty]
        if len(payers) < promo.buy_qty:
            break
        gifts = [i for i in reward if i not in used and i not in payers][
            : promo.get_qty
        ]
        if len(gifts) < promo.get_qty:
            break
        used.update(payers, gifts)
        free += sum((units[i][1] for i in gifts), Decimal("0"))
    pct = min(promo.value, Decimal("100")) / Decimal("100")
    return free * pct


def _combo_discount(promo: Promotion, lines: list[tuple[Any, Decimal]]) -> Decimal:
    """Complete combos × (regular price of the cheapest units − combo price)."""
    components = [(c.product_id, c.quantity) for c in promo.combo_items.all()]
    if not components or any(q < 1 for _, q in components):
        return Decimal("0")
    by_product: dict[Any, list[Decimal]] = {}
    for product, price in _units(lines):
        if product is not None:
            by_product.setdefault(product.pk, []).append(price)
    for prices in by_product.values():
        prices.sort()
    combos = min(len(by_product.get(pid, [])) // q for pid, q in components)
    if combos == 0:
        return Decimal("0")
    regular = sum(
        (sum(by_product[pid][: q * combos], Decimal("0")) for pid, q in components),
        Decimal("0"),
    )
    return max(regular - promo.value * combos, Decimal("0"))


def discount_for(promo: Promotion, lines: list[tuple[Any, Decimal]]) -> Decimal:
    """Discount on ``lines`` (item, net line total) for one promotion."""
    if promo.kind == Promotion.Kind.BUY_GET:
        return _buy_get_discount(promo, lines).quantize(CENT)
    if promo.kind == Promotion.Kind.COMBO:
        return _combo_discount(promo, lines).quantize(CENT)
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
    qs = Promotion.objects.filter(is_active=True).prefetch_related("combo_items")
    return qs.filter(tenant=tenant) if tenant is not None else qs


def find_coupon(code: str, tenant, when: datetime | None = None) -> Promotion | None:
    code = code.strip()
    if not code:
        return None
    when = when or timezone.now()
    promo = _scoped(tenant).filter(code__iexact=code).first()
    return promo if promo and is_active_at(promo, when) else None


def in_birthday_week(birthday, when: datetime, days: int = 3) -> bool:
    """Within ``days`` of the birthday, across year ends and 29 February."""
    if birthday is None:
        return False
    today = timezone.localtime(when).date()
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            candidate = birthday.replace(year=year)
        except ValueError:  # 29 Feb in a non-leap year
            candidate = birthday.replace(year=year, day=28)
        if abs((candidate - today).days) <= days:
            return True
    return False


def meets_conditions(
    promo: Promotion, order, lines: list[tuple[Any, Decimal]], at: datetime
) -> bool:
    """Order-level conditions; schedule and visits are checked by the caller."""
    if promo.min_guests and (order.guests or 0) < promo.min_guests:
        return False
    if promo.min_subtotal:
        net = sum((total for _, total in lines), Decimal("0"))
        if net < promo.min_subtotal:
            return False
    if promo.channel and order.source != promo.channel:
        return False
    if promo.birthday_only and not (
        order.customer and in_birthday_week(order.customer.birthday, at)
    ):
        return False
    return True


def best_promotion(
    order, lines: list[tuple[Any, Decimal]], when: datetime | None = None
) -> tuple[Promotion | None, Decimal]:
    """Largest single discount among automatic promos, coupon and confirmed promo.

    Automatic promotions (happy hour, weekday) are judged by when the order was
    opened, so the total does not change if it is paid after the window ends.
    A coupon or a staff-confirmed promotion is judged now, when it is redeemed.
    Promotions with a customer action (``requirement``) never apply on their
    own: staff confirms them on the order.
    """
    opened = when or order.created_at or timezone.now()
    candidates = [
        (promo, opened)
        for promo in _scoped(order.tenant).filter(code="", requirement="")
    ]
    if order.coupon_code:
        coupon = find_coupon(order.coupon_code, order.tenant)
        if coupon:
            candidates.append((coupon, timezone.now()))
    confirmed = getattr(order, "confirmed_promotion", None)
    if confirmed is not None and confirmed.is_active:
        candidates.append((confirmed, timezone.now()))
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
        if not meets_conditions(promo, order, lines, at):
            continue
        amount = discount_for(promo, lines)
        if amount > best[1]:
            best = (promo, amount)
    return best
