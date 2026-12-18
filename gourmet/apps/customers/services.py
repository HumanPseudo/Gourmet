from __future__ import annotations

from decimal import Decimal

from django.db.models import Count, DecimalField, Max, Q, QuerySet, Sum, Value
from django.db.models.functions import Coalesce

from .models import Customer, normalize_phone

CLOSED = "closed"


def with_stats(qs: QuerySet[Customer]) -> QuerySet[Customer]:
    """Annotate visits (closed orders), total spent and last visit."""
    closed = Q(orders__status=CLOSED)
    return qs.annotate(
        visits=Count("orders", filter=closed, distinct=True),
        total_spent=Coalesce(
            Sum("orders__total", filter=closed),
            Value(Decimal("0")),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        ),
        last_visit=Max("orders__closed_at", filter=closed),
    )


def scoped(tenant) -> QuerySet[Customer]:
    qs = Customer.objects.all()
    return qs.filter(tenant=tenant) if tenant is not None else qs


def find_or_create(tenant, phone: str, name: str = "") -> Customer | None:
    """Customer for this phone in the tenant, creating it if new."""
    digits = normalize_phone(phone)
    if len(digits) < 7:
        return None
    customer = Customer.objects.filter(tenant=tenant, phone=digits).first()
    if customer is None:
        return Customer.objects.create(
            tenant=tenant, phone=digits, name=(name or digits).strip()[:150]
        )
    if name and customer.name == customer.phone:
        customer.name = name.strip()[:150]
        customer.save(update_fields=["name", "updated_at"])
    return customer


def visit_count(customer: Customer | None) -> int:
    if customer is None:
        return 0
    from gourmet.apps.orders.models import Order

    # Visits in every branch of the company count.
    return Order._base_manager.filter(customer=customer, status=CLOSED).count()
