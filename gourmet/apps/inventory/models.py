from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import models
from django.utils import timezone

from gourmet.apps.accounts.branches import BranchScopedManager

if TYPE_CHECKING:
    from gourmet.apps.menu.models import Product


class InventoryItem(models.Model):
    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="inventory_items",
        db_index=True,
    )
    name: models.CharField[str, str] = models.CharField(max_length=200)
    unit: models.CharField[str, str] = models.CharField(
        max_length=20, verbose_name="Unit (kg, unit, liter, pack)"
    )
    # Stock lives per branch in BranchStock; catalog, recipes and cost are shared.
    cost_price: models.DecimalField[Decimal | None, Decimal | None] = (
        models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    )
    previous_cost_price: models.DecimalField[Decimal | None, Decimal | None] = (
        models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    )
    cost_changed_at: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "inventory items"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="inventory_item_tenant_name_uniq"
            )
        ]

    def __str__(self) -> str:
        return self.name

    COST_ALERT_DAYS = 30

    def set_cost_price(self, value: Decimal | None) -> None:
        """Update the unit cost, remembering the old one for the rise alert."""
        if value != self.cost_price and self.cost_price is not None:
            self.previous_cost_price = self.cost_price
            self.cost_changed_at = timezone.now()
        self.cost_price = value

    @property
    def cost_increase_pct(self) -> Decimal | None:
        """Percent rise of the last cost change, if recent and upward."""
        if not (self.cost_price and self.previous_cost_price and self.cost_changed_at):
            return None
        if self.cost_price <= self.previous_cost_price:
            return None
        if timezone.now() - self.cost_changed_at > timedelta(days=self.COST_ALERT_DAYS):
            return None
        rise = (self.cost_price - self.previous_cost_price) / self.previous_cost_price
        return (rise * 100).quantize(Decimal("0.1"))


class BranchStock(models.Model):
    """How much of an item a branch has, and its reorder point."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    item: models.ForeignKey[InventoryItem, InventoryItem] = models.ForeignKey(
        InventoryItem, on_delete=models.CASCADE, related_name="levels"
    )
    branch: models.ForeignKey[Any, Any] = models.ForeignKey(
        "accounts.Branch",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="stock_levels",
        help_text="Vacío solo para insumos sin empresa (modo de un restaurante)",
    )
    stock: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal("0.000")
    )
    min_stock: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=3, default=Decimal("0.000")
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["item", "branch"],
                name="inventory_branchstock_item_branch_uniq",
                nulls_distinct=False,
            )
        ]

    def __str__(self) -> str:
        return f"{self.item} @ {self.branch}: {self.stock}"


class ProductRecipe(models.Model):
    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    product: models.ForeignKey[Product, Product] = models.ForeignKey(
        "menu.Product", on_delete=models.CASCADE, related_name="recipes"
    )
    item: models.ForeignKey[InventoryItem, InventoryItem] = models.ForeignKey(
        InventoryItem, on_delete=models.CASCADE, related_name="recipes"
    )
    quantity: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=3
    )

    class Meta:
        unique_together = [("product", "item")]
        ordering = ["product__name", "item__name"]

    def __str__(self) -> str:
        return f"{self.product.name} → {self.item.name} x{self.quantity}"


class InventoryMovement(models.Model):
    class Type(models.TextChoices):
        IN = "in", "In"
        OUT = "out", "Out"
        WASTE = "waste", "Merma"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    item: models.ForeignKey[InventoryItem, InventoryItem] = models.ForeignKey(
        InventoryItem, on_delete=models.CASCADE, related_name="movements"
    )
    type: models.CharField[str, str] = models.CharField(
        max_length=8, choices=Type.choices
    )
    quantity: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=3
    )
    reference: models.CharField[str, str] = models.CharField(max_length=100, blank=True)
    branch: models.ForeignKey[Any, Any] = models.ForeignKey(
        "accounts.Branch",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="inventory_movements",
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    objects = BranchScopedManager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.type} {self.item.name} x{self.quantity}"


class Supplier(models.Model):
    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="suppliers",
    )
    name: models.CharField[str, str] = models.CharField(max_length=150)
    nit: models.CharField[str, str] = models.CharField(
        max_length=30, blank=True, default=""
    )
    contact_name: models.CharField[str, str] = models.CharField(
        max_length=150, blank=True, default=""
    )
    phone: models.CharField[str, str] = models.CharField(
        max_length=30, blank=True, default=""
    )
    email: models.EmailField[str, str] = models.EmailField(blank=True, default="")
    notes: models.TextField[str, str] = models.TextField(blank=True, default="")
    payment_terms_days: models.PositiveIntegerField[int, int] = (
        models.PositiveIntegerField(default=0, help_text="Días de plazo para pagar")
    )
    is_active: models.BooleanField[bool, bool] = models.BooleanField(default=True)
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Borrador"
        ORDERED = "ordered", "Pedida"
        RECEIVED = "received", "Recibida"
        CANCELLED = "cancelled", "Cancelada"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="purchase_orders",
    )
    branch = models.ForeignKey(
        "accounts.Branch",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="purchase_orders",
        help_text="Sucursal que recibe la mercancía",
    )
    branch_sources = ()

    objects = BranchScopedManager()
    supplier: models.ForeignKey[Supplier, Supplier] = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, related_name="purchase_orders"
    )
    status: models.CharField[str, str] = models.CharField(
        max_length=10, choices=Status.choices, default=Status.DRAFT
    )
    notes: models.TextField[str, str] = models.TextField(blank=True, default="")
    created_by: models.ForeignKey[Any, Any] = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    ordered_at: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )
    received_at: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )
    due_date: models.DateField[Any, Any] = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"OC {self.short_id} · {self.supplier}"

    @property
    def short_id(self) -> str:
        return self.pk.hex[:6].upper()

    @property
    def total(self) -> Decimal:
        return sum((line.subtotal for line in self.lines.all()), Decimal("0")).quantize(
            Decimal("0.01")
        )


class PurchaseOrderLine(models.Model):
    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    purchase_order: models.ForeignKey[PurchaseOrder, PurchaseOrder] = models.ForeignKey(
        PurchaseOrder, on_delete=models.CASCADE, related_name="lines"
    )
    item: models.ForeignKey[InventoryItem, InventoryItem] = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="purchase_lines"
    )
    quantity: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=3
    )
    unit_cost: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=2
    )
    received_quantity: models.DecimalField[Decimal | None, Decimal | None] = (
        models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    )

    def __str__(self) -> str:
        return f"{self.item} x {self.quantity}"

    @property
    def subtotal(self) -> Decimal:
        qty = (
            self.received_quantity
            if self.received_quantity is not None
            else (self.quantity)
        )
        return qty * self.unit_cost


class SupplierPayment(models.Model):
    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    supplier: models.ForeignKey[Supplier, Supplier] = models.ForeignKey(
        Supplier, on_delete=models.CASCADE, related_name="payments"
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
        return f"{self.supplier} pago {self.amount}"


class WasteReason(models.Model):
    """Restaurant's catalog of reasons offered when cancelling cooked items."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="waste_reasons",
    )
    name: models.CharField[str, str] = models.CharField(max_length=80)
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="inventory_waste_reason_uniq"
            )
        ]

    def __str__(self) -> str:
        return self.name


# Offered while a restaurant has not configured its own catalog.
DEFAULT_WASTE_REASONS = (
    "Error de preparación",
    "Se cayó o se dañó",
    "Cliente se retiró",
    "Devolución del cliente",
    "Pedido duplicado",
)
