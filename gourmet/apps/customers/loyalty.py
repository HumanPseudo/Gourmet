"""Loyalty points: earn on closed orders, redeem as a discount."""

from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F

from .models import Customer, LoyaltyEntry


def rates(tenant) -> tuple[int, int]:
    """(points per $1.000, pesos per point) for the tenant."""
    earn = getattr(tenant, "loyalty_points_per_1000", None)
    value = getattr(tenant, "loyalty_point_value", None)
    return (
        settings.LOYALTY_POINTS_PER_1000 if earn is None else earn,
        settings.LOYALTY_POINT_VALUE if value is None else value,
    )


def points_value(tenant, points: int) -> Decimal:
    return Decimal(points * rates(tenant)[1])


def earned_for(tenant, total: Decimal) -> int:
    per_1000, _ = rates(tenant)
    return int(total // 1000) * per_1000


def _book(customer: Customer, order, kind: str, points: int) -> None:
    if points == 0:
        return
    try:
        with transaction.atomic():
            LoyaltyEntry.objects.create(
                customer=customer, order=order, kind=kind, points=points
            )
    except IntegrityError:
        return  # already booked for this order (e.g. it was reopened and closed)
    Customer.objects.filter(pk=customer.pk).update(points=F("points") + points)


def settle(order) -> None:
    """On close: take the redeemed points and add the earned ones."""
    customer = order.customer
    if customer is None:
        return
    customer.refresh_from_db(fields=["points"])
    redeemed = min(order.points_redeemed, max(customer.points, 0))
    _book(customer, order, LoyaltyEntry.Kind.REDEEM, -redeemed)
    _book(
        customer, order, LoyaltyEntry.Kind.EARN, earned_for(order.tenant, order.total)
    )
