from __future__ import annotations

import uuid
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
    allergies: models.CharField[str, str] = models.CharField(
        max_length=255, blank=True, default=""
    )
    notes: models.TextField[str, str] = models.TextField(blank=True, default="")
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
