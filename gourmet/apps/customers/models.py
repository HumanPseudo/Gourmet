from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from django.db import models


def normalize_phone(phone: str) -> str:
    """Digits only; a Colombian +57 prefix on a 10-digit mobile is dropped."""
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    if len(digits) == 12 and digits.startswith("57"):
        return digits[2:]
    return digits


class Customer(models.Model):
    """A restaurant guest, identified by phone within a tenant."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="customers",
    )
    name: models.CharField[str, str] = models.CharField(max_length=150)
    phone: models.CharField[str, str] = models.CharField(max_length=20)
    email: models.EmailField[str, str] = models.EmailField(blank=True, default="")
    birthday: models.DateField[Any, Any] = models.DateField(null=True, blank=True)
    allergies: models.CharField[str, str] = models.CharField(
        max_length=255, blank=True, default=""
    )
    notes: models.TextField[str, str] = models.TextField(blank=True, default="")
    points: models.IntegerField[int, int] = models.IntegerField(default=0)
    credit_limit: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Cupo para ventas a crédito; 0 = sin crédito",
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "phone"], name="customers_tenant_phone_uniq"
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.phone})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.phone = normalize_phone(self.phone)
        super().save(*args, **kwargs)


class LoyaltyEntry(models.Model):
    """Ledger of points earned and redeemed, one row per order and kind."""

    class Kind(models.TextChoices):
        EARN = "earn", "Ganados"
        REDEEM = "redeem", "Canjeados"
        ADJUST = "adjust", "Ajuste"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    customer: models.ForeignKey[Customer, Customer] = models.ForeignKey(
        Customer, on_delete=models.CASCADE, related_name="loyalty_entries"
    )
    order: models.ForeignKey[Any, Any] = models.ForeignKey(
        "orders.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="loyalty_entries",
    )
    kind: models.CharField[str, str] = models.CharField(
        max_length=10, choices=Kind.choices
    )
    points: models.IntegerField[int, int] = models.IntegerField()
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "kind"],
                condition=models.Q(order__isnull=False),
                name="customers_loyalty_order_kind_uniq",
            )
        ]

    def __str__(self) -> str:
        return f"{self.customer} {self.points:+d}"


class CustomerPayment(models.Model):
    """A payment (abono) against the customer's credit balance."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    customer: models.ForeignKey[Customer, Customer] = models.ForeignKey(
        Customer, on_delete=models.CASCADE, related_name="credit_payments"
    )
    amount: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2
    )
    method: models.CharField[str, str] = models.CharField(max_length=16)
    reference: models.CharField[str, str] = models.CharField(
        max_length=100, blank=True, default=""
    )
    created_by: models.ForeignKey[Any, Any] = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.customer} abono {self.amount}"
