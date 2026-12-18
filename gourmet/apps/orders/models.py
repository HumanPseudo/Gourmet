from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import models
from django.utils import timezone

from gourmet.apps.accounts.branches import (
    BranchScopedManager,
    OrderBranchManager,
    assign_branch,
)

if TYPE_CHECKING:
    from gourmet.apps.menu.models import Product
    from gourmet.apps.tables.models import Table


class Order(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"
        CANCELLED = "cancelled", "Cancelled"

    class Source(models.TextChoices):
        POS = "pos", "POS (Mesero)"
        QR = "qr", "Autogestión (QR Cliente)"
        LINK = "link", "Link de pedidos (redes)"

    class Fulfillment(models.TextChoices):
        PICKUP = "pickup", "Recoge en el local"
        DELIVERY = "delivery", "Domicilio"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="orders",
        db_index=True,
    )
    branch = models.ForeignKey(
        "accounts.Branch",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="orders",
        help_text="Sucursal; se asigna sola al crear (ver accounts/branches.py)",
    )
    branch_sources = ("table",)

    objects = BranchScopedManager()
    table: models.ForeignKey[Table | None, Table | None] = models.ForeignKey(
        "tables.Table",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    customer_name: models.CharField[str, str] = models.CharField(
        max_length=100, blank=True, default=""
    )
    customer_phone: models.CharField[str, str] = models.CharField(
        max_length=30, blank=True, default=""
    )
    fulfillment: models.CharField[str, str] = models.CharField(
        max_length=10, choices=Fulfillment.choices, blank=True, default=""
    )
    delivery_address: models.CharField[str, str] = models.CharField(
        max_length=250, blank=True, default=""
    )
    client_ip: models.GenericIPAddressField[str | None, str | None] = (
        models.GenericIPAddressField(null=True, blank=True)
    )
    opened_by: models.ForeignKey[Any, Any] = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opened_orders",
    )
    status: models.CharField[str, str] = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    source: models.CharField[str, str] = models.CharField(
        max_length=16,
        choices=Source.choices,
        default=Source.POS,
        db_index=True,
        verbose_name="Order source",
    )
    subtotal: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    total: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    discount_amount: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    promotion: models.ForeignKey[Any, Any] = models.ForeignKey(
        "orders.Promotion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    coupon_code: models.CharField[str, str] = models.CharField(
        max_length=30, blank=True, default=""
    )
    customer: models.ForeignKey[Any, Any] = models.ForeignKey(
        "customers.Customer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
    )
    points_redeemed: models.PositiveIntegerField[int, int] = (
        models.PositiveIntegerField(default=0)
    )
    points_discount: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    notes: models.TextField[str, str] = models.TextField(blank=True, default="")
    guests: models.PositiveSmallIntegerField[int, int] = (
        models.PositiveSmallIntegerField(default=0, help_text="Personas en la mesa")
    )
    confirmed_promotion: models.ForeignKey[Any, Any] = models.ForeignKey(
        "orders.Promotion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="confirmed_orders",
        help_text="Promoción con acción del cliente verificada por el personal",
    )
    ticket: models.PositiveIntegerField[int, int] = models.PositiveIntegerField(
        default=0, help_text="Turno del día por restaurante (pantalla de cola)"
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now=True)
    closed_at: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Order {self.pk} ({self.status})"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self._state.adding:
            assign_branch(self, *self.branch_sources)
        if self._state.adding and not self.ticket:
            # Daily turn number, restarted each local day, per branch.
            today = timezone.localdate()
            same_day = Order._base_manager.filter(created_at__date=today)
            if self.tenant_id is None:
                same_day = same_day.filter(tenant__isnull=True)
            else:
                same_day = same_day.filter(tenant_id=self.tenant_id)
                if self.branch_id is not None:
                    same_day = same_day.filter(branch_id=self.branch_id)
            last = same_day.aggregate(m=models.Max("ticket"))["m"]
            self.ticket = (last or 0) + 1
        super().save(*args, **kwargs)

    @property
    def first_name(self) -> str:
        return (self.customer_name or "").split(" ")[0][:14]


class OrderItem(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PREPARING = "preparing", "Preparing"
        READY = "ready", "Ready"
        SERVED = "served", "Served"
        CANCELLED = "cancelled", "Cancelled"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    order: models.ForeignKey[Order, Order] = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="items"
    )
    product: models.ForeignKey[Product | None, Product | None] = models.ForeignKey(
        "menu.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    product_name: models.CharField[str, str] = models.CharField(max_length=255)
    product_price: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=2
    )
    tax_rate: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=5, decimal_places=4, default=Decimal("0.0000")
    )
    discount_percent: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    quantity: models.PositiveSmallIntegerField[int, int] = (
        models.PositiveSmallIntegerField(default=1)
    )
    notes: models.TextField[str, str] = models.TextField(blank=True, default="")
    selected_options: models.JSONField = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Selected options",
    )
    status: models.CharField[str, str] = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    priority: models.SmallIntegerField[int, int] = models.SmallIntegerField(default=0)
    started_at: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now=True)

    objects = OrderBranchManager()

    class Meta:
        ordering = ["priority", "created_at"]

    def __str__(self) -> str:
        return f"{self.product_name} x{self.quantity}"

    @property
    def options_summary(self) -> str:
        if not self.selected_options:
            return ""

        return " / ".join(
            f"{option.get('group_name')}: {option.get('value_name')}"
            for option in self.selected_options
        )


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        CARD = "card", "Card"
        TRANSFER = "transfer", "Transfer"
        OTHER = "other", "Other"
        CREDIT = "credit", "Credit"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    order: models.ForeignKey[Order, Order] = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="payments"
    )
    amount: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2
    )
    tip: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=2, default=Decimal("0.00")
    )
    method: models.CharField[str, str] = models.CharField(
        max_length=16, choices=Method.choices
    )
    reference: models.CharField[str, str] = models.CharField(max_length=100, blank=True)
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    objects = OrderBranchManager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.method} {self.amount}"


class Invoice(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    order: models.ForeignKey[Order, Order] = models.ForeignKey(
        Order, on_delete=models.PROTECT, related_name="invoices"
    )
    cufe: models.CharField[str, str] = models.CharField(
        max_length=96, unique=True, blank=True, default=""
    )
    xml: models.TextField[str, str] = models.TextField(blank=True, default="")
    status: models.CharField[str, str] = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    dian_response: models.TextField[str, str] = models.TextField(blank=True, default="")
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now=True)

    objects = OrderBranchManager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Invoice {self.pk} ({self.status})"


class BillSplit(models.Model):
    class Method(models.TextChoices):
        BY_ITEMS = "by_items", "By Items"
        BY_PERCENTAGE = "by_percentage", "By Percentage"
        EQUAL = "equal", "Equal"

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    order: models.ForeignKey[Order, Order] = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="splits"
    )
    label: models.CharField[str, str] = models.CharField(max_length=100)
    method: models.CharField[str, str] = models.CharField(
        max_length=16, choices=Method.choices, default=Method.BY_ITEMS
    )
    percentage: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    amount: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    paid: models.BooleanField[bool, bool] = models.BooleanField(default=False)
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    objects = OrderBranchManager()

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"Split {self.label} ({self.amount})"


class BillSplitItem(models.Model):
    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    split: models.ForeignKey[BillSplit, BillSplit] = models.ForeignKey(
        BillSplit, on_delete=models.CASCADE, related_name="items"
    )
    order_item: models.ForeignKey[OrderItem, OrderItem] = models.ForeignKey(
        OrderItem, on_delete=models.CASCADE
    )
    quantity: models.PositiveSmallIntegerField[int, int] = (
        models.PositiveSmallIntegerField(default=1)
    )

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"SplitItem {self.order_item} x{self.quantity}"


class DailyClose(models.Model):
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="daily_closes",
        db_index=True,
    )
    branch = models.ForeignKey(
        "accounts.Branch",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="daily_closes",
        help_text="Sucursal; se asigna sola al crear (ver accounts/branches.py)",
    )
    branch_sources = ()

    objects = BranchScopedManager()
    closed_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    closed_by: models.ForeignKey[Any, Any] = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    total_sales: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=14, decimal_places=2
    )
    total_cash: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=14, decimal_places=2
    )
    cash_opening: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    cash_counted: models.DecimalField[Decimal | None, Decimal | None] = (
        models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    )

    class Meta:
        ordering = ["-closed_at"]

    def __str__(self) -> str:
        return f"Close {self.closed_at:%Y-%m-%d %H:%M}"

    @property
    def diff(self) -> Decimal:
        return (self.cash_counted or Decimal("0")) - self.cash_opening - self.total_cash


class Promotion(models.Model):
    """A discount applied automatically (by day/time) or with a coupon code."""

    class Kind(models.TextChoices):
        PERCENT = "percent", "Porcentaje"
        AMOUNT = "amount", "Monto fijo"
        BUY_GET = "buy_get", "Compra X, lleva Y"
        COMBO = "combo", "Combo a precio fijo"

    WEEKDAY_LABELS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant = models.ForeignKey(
        "accounts.Tenant",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="promotions",
    )
    name: models.CharField[str, str] = models.CharField(max_length=100)
    kind: models.CharField[str, str] = models.CharField(
        max_length=10, choices=Kind.choices, default=Kind.PERCENT
    )
    value: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=2
    )
    code: models.CharField[str, str] = models.CharField(
        max_length=30,
        blank=True,
        default="",
        help_text="Vacío = se aplica sola en su horario; con código = cupón.",
    )
    category: models.ForeignKey[Any, Any] = models.ForeignKey(
        "menu.Category",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="promotions",
    )
    # "Compra X, lleva Y": buy_qty units of the buy scope (product, else
    # category, else any) give get_qty units of the reward scope (get_product,
    # else get_category, else the buy scope) at ``value`` % off. 2x1 = 1+1 al
    # 100 %, 3x2 = 2+1 al 100 %, segunda a mitad = 1+1 al 50 %.
    product: models.ForeignKey[Any, Any] = models.ForeignKey(
        "menu.Product",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="promotions",
    )
    buy_qty: models.PositiveSmallIntegerField[int, int] = (
        models.PositiveSmallIntegerField(default=1)
    )
    get_qty: models.PositiveSmallIntegerField[int, int] = (
        models.PositiveSmallIntegerField(default=1)
    )
    get_product: models.ForeignKey[Any, Any] = models.ForeignKey(
        "menu.Product",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reward_promotions",
    )
    get_category: models.ForeignKey[Any, Any] = models.ForeignKey(
        "menu.Category",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reward_promotions",
    )
    weekdays: models.CharField[str, str] = models.CharField(
        max_length=7,
        blank=True,
        default="",
        help_text="Días de la semana: 0=lunes … 6=domingo. Vacío = todos.",
    )
    start_time: models.TimeField[Any, Any] = models.TimeField(null=True, blank=True)
    end_time: models.TimeField[Any, Any] = models.TimeField(null=True, blank=True)
    valid_from: models.DateField[Any, Any] = models.DateField(null=True, blank=True)
    valid_until: models.DateField[Any, Any] = models.DateField(null=True, blank=True)
    max_uses: models.PositiveIntegerField[int | None, int | None] = (
        models.PositiveIntegerField(null=True, blank=True)
    )
    min_visits: models.PositiveIntegerField[int, int] = models.PositiveIntegerField(
        default=0,
        help_text="Solo para clientes con al menos estas visitas (0 = todos).",
    )
    # Extra conditions; all configured conditions must hold.
    requirement: models.CharField[str, str] = models.CharField(
        max_length=150,
        blank=True,
        default="",
        help_text="Acción del cliente (ej. «Síguenos en Instagram»). "
        "No se aplica sola: el personal la confirma en la orden.",
    )
    min_guests: models.PositiveSmallIntegerField[int, int] = (
        models.PositiveSmallIntegerField(default=0, help_text="Mínimo de personas")
    )
    min_subtotal: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), help_text="Gasto mínimo"
    )
    birthday_only: models.BooleanField[bool, bool] = models.BooleanField(
        default=False, help_text="Solo en la semana de cumpleaños del cliente"
    )
    channel: models.CharField[str, str] = models.CharField(
        max_length=10,
        blank=True,
        default="",
        choices=Order.Source.choices,
        help_text="Vacío = todos los canales",
    )
    uses: models.PositiveIntegerField[int, int] = models.PositiveIntegerField(default=0)
    is_active: models.BooleanField[bool, bool] = models.BooleanField(default=True)
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def summary(self) -> str:
        """Human description of what the promotion gives."""
        if self.kind == self.Kind.PERCENT:
            return f"{self.value:g}%"
        if self.kind == self.Kind.AMOUNT:
            return f"${self.value:,.0f}".replace(",", ".")
        if self.kind == self.Kind.COMBO:
            parts = ", ".join(
                f"{c.quantity}× {c.product.name}" for c in self.combo_items.all()
            )
            return f"{parts} por ${self.value:,.0f}".replace(",", ".")
        buy = (
            self.product.name
            if self.product
            else (self.category.name if self.category else "cualquier producto")
        )
        reward = (
            self.get_product.name
            if self.get_product
            else (self.get_category.name if self.get_category else "igual")
        )
        off = "gratis" if self.value >= 100 else f"al {self.value:g}% menos"
        return f"Compra {self.buy_qty} {buy}, lleva {self.get_qty} {reward} {off}"

    @property
    def conditions(self) -> list[str]:
        """Conditions beyond schedule, for listings."""
        out = []
        if self.requirement:
            out.append(f"si el cliente: {self.requirement}")
        if self.min_guests:
            out.append(f"{self.min_guests}+ personas")
        if self.min_subtotal:
            out.append(f"desde ${self.min_subtotal:,.0f}".replace(",", "."))
        if self.birthday_only:
            out.append("semana de cumpleaños")
        if self.channel:
            out.append(
                {"qr": "solo QR", "link": "solo link de redes"}.get(
                    self.channel, "solo en caja"
                )
            )
        if self.min_visits:
            out.append(f"clientes con {self.min_visits}+ visitas")
        return out

    @property
    def weekday_labels(self) -> str:
        if not self.weekdays:
            return "Todos los días"
        return ", ".join(self.WEEKDAY_LABELS[int(d)] for d in sorted(self.weekdays))


class PromotionComboItem(models.Model):
    """A product and quantity that make up a combo promotion."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    promotion: models.ForeignKey[Promotion, Promotion] = models.ForeignKey(
        Promotion, on_delete=models.CASCADE, related_name="combo_items"
    )
    product: models.ForeignKey[Any, Any] = models.ForeignKey(
        "menu.Product", on_delete=models.CASCADE, related_name="combo_items"
    )
    quantity: models.PositiveSmallIntegerField[int, int] = (
        models.PositiveSmallIntegerField(default=1)
    )

    class Meta:
        unique_together = [("promotion", "product")]

    def __str__(self) -> str:
        return f"{self.quantity}× {self.product}"
