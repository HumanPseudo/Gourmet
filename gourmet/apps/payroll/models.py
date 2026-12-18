from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import models
from django.utils.crypto import salted_hmac

from gourmet.apps.accounts.branches import BranchScopedManager, EmployeeBranchManager


def hash_pin(pin: str) -> str:
    return salted_hmac("payroll.pin", pin).hexdigest()


class Employee(models.Model):
    class Position(models.TextChoices):
        WAITER = "waiter", "Mesero"
        COOK = "cook", "Cocinero"
        CASHIER = "cashier", "Cajero"
        OTHER = "other", "Otro"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="employees",
    )
    branch = models.ForeignKey(
        "accounts.Branch",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="employees",
        help_text="Sucursal; se asigna sola al crear (ver accounts/branches.py)",
    )
    branch_sources = ()

    objects = BranchScopedManager()
    user: models.OneToOneField[Any, Any] = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="employee",
        help_text="Usuario del sistema, para atribuirle las propinas de sus órdenes",
    )
    name: models.CharField[str, str] = models.CharField(max_length=150)
    document: models.CharField[str, str] = models.CharField(
        max_length=30, blank=True, default=""
    )
    position: models.CharField[str, str] = models.CharField(
        max_length=10, choices=Position.choices, default=Position.WAITER
    )
    monthly_salary: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    hourly_rate: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Para empleados por horas; si es mayor a 0 se paga por hora",
    )
    pin_hash: models.CharField[str, str] = models.CharField(
        max_length=64, blank=True, default=""
    )
    is_active: models.BooleanField[bool, bool] = models.BooleanField(default=True)
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "pin_hash"],
                condition=~models.Q(pin_hash=""),
                name="payroll_employee_pin_uniq",
            )
        ]

    def __str__(self) -> str:
        return self.name

    def set_pin(self, pin: str) -> None:
        self.pin_hash = hash_pin(pin) if pin else ""

    @property
    def open_entry(self) -> TimeEntry | None:
        return self.time_entries.filter(clock_out__isnull=True).first()


class Shift(models.Model):
    """Planned schedule for one employee on one day."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    employee: models.ForeignKey[Employee, Employee] = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="shifts"
    )
    date: models.DateField[Any, Any] = models.DateField()
    start: models.TimeField[Any, Any] = models.TimeField()
    end: models.TimeField[Any, Any] = models.TimeField()

    objects = EmployeeBranchManager()

    class Meta:
        ordering = ["date", "start"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee", "date"], name="payroll_shift_employee_day_uniq"
            )
        ]

    def __str__(self) -> str:
        return f"{self.employee} {self.date} {self.start:%H:%M}-{self.end:%H:%M}"


class TimeEntry(models.Model):
    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    employee: models.ForeignKey[Employee, Employee] = models.ForeignKey(
        Employee, on_delete=models.CASCADE, related_name="time_entries"
    )
    clock_in: models.DateTimeField[Any, Any] = models.DateTimeField()
    clock_out: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )
    edited: models.BooleanField[bool, bool] = models.BooleanField(default=False)

    objects = EmployeeBranchManager()

    class Meta:
        ordering = ["-clock_in"]

    def __str__(self) -> str:
        return f"{self.employee} {self.clock_in:%Y-%m-%d %H:%M}"

    @property
    def hours(self) -> Decimal:
        if self.clock_out is None:
            return Decimal("0")
        seconds = (self.clock_out - self.clock_in).total_seconds()
        return (Decimal(seconds) / 3600).quantize(Decimal("0.01"))
