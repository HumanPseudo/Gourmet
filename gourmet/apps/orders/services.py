from __future__ import annotations

import hashlib
import logging
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import models, transaction
from django.db.models import Prefetch, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone

from gourmet.apps.customers.loyalty import points_value
from gourmet.apps.customers.loyalty import settle as settle_loyalty
from gourmet.apps.customers.models import Customer
from gourmet.apps.inventory import stock as stock_levels
from gourmet.apps.inventory.models import InventoryMovement, ProductRecipe
from gourmet.apps.menu import branch_menu
from gourmet.apps.menu.models import Product
from gourmet.apps.menu.services import MenuOptionService
from gourmet.apps.tables.models import Table

from .models import (
    BillSplit,
    BillSplitItem,
    Invoice,
    Order,
    OrderItem,
    Payment,
    Promotion,
)
from .promotions import best_promotion, find_coupon

logger = logging.getLogger(__name__)

TAX_RATES: dict[str, Decimal] = {
    "INC_8": Decimal("0.08"),
    "IVA_19": Decimal("0.19"),
    "IVA_5": Decimal("0.05"),
    "EXENTO": Decimal("0.00"),
}


def charges_tax(tenant) -> bool:
    """Whether this restaurant charges INC/IVA (per-tenant regime or global)."""
    regime = getattr(tenant, "tax_regime", "") or ""
    if regime == "none":
        return False
    if regime in ("inc", "iva"):
        return True
    return bool(settings.TAX_RESPONSIBLE)


def tax_rate_for(tax_type: str, tenant) -> Decimal:
    """Rate snapshotted on a new order item.

    Products default to INC 8 % (food consumed at the restaurant). Under the
    IVA regime (fast food, franchises, takeaway) that same food pays IVA 19 %.
    Explicit IVA 5 %, IVA 19 % and exempt products keep their own rate.
    """
    if not charges_tax(tenant):
        return Decimal("0.00")
    if tax_type == "INC_8" and getattr(tenant, "tax_regime", "") == "iva":
        tax_type = "IVA_19"
    return TAX_RATES.get(tax_type, Decimal("0.00"))


KITCHEN_ACTORS = {"kitchen", "admin"}
WAITER_ACTORS = {"waiter", "admin"}
BOTH_ACTORS = {"kitchen", "waiter", "admin"}

# (estado_actual, estado_destino) -> (roles permitidos, efecto inventario)
TRANSITIONS: dict[tuple[str, str], tuple[set[str], str | None]] = {
    ("pending", "preparing"): (KITCHEN_ACTORS, "deduct"),
    ("preparing", "ready"): (KITCHEN_ACTORS, None),
    ("preparing", "pending"): (BOTH_ACTORS, "reverse"),
    ("ready", "preparing"): (BOTH_ACTORS, None),
    ("ready", "served"): (WAITER_ACTORS, None),
    ("ready", "cancelled"): (WAITER_ACTORS, "waste"),
    ("preparing", "cancelled"): (WAITER_ACTORS, "reverse"),
    ("pending", "served"): (WAITER_ACTORS, "deduct"),
    ("served", "ready"): (WAITER_ACTORS, None),
    ("served", "pending"): (WAITER_ACTORS, "reverse"),
    ("served", "cancelled"): (WAITER_ACTORS, "reverse"),
}

PREP_ONLY = {
    ("pending", "preparing"),
    ("preparing", "ready"),
    ("preparing", "pending"),
    ("ready", "preparing"),
    ("ready", "served"),
    ("ready", "cancelled"),
    ("preparing", "cancelled"),
    ("served", "ready"),
}

NO_PREP_ONLY = {
    ("pending", "served"),
    ("served", "pending"),
    ("served", "cancelled"),
}


class OrderService:
    STATE_RANK: dict[str, int] = {
        OrderItem.Status.PENDING: 0,
        OrderItem.Status.PREPARING: 1,
        OrderItem.Status.READY: 2,
        OrderItem.Status.SERVED: 3,
    }

    # Consultas base
    @staticmethod
    def _order_queryset(tenant=None) -> QuerySet[Order]:
        qs = Order.objects.prefetch_related(
            Prefetch("items", queryset=OrderItem.objects.all()),
            Prefetch("payments", queryset=Payment.objects.all()),
        ).select_related("table")
        return qs.filter(tenant=tenant) if tenant is not None else qs

    @staticmethod
    def list_orders(status: str | None = None, tenant=None) -> QuerySet[Order]:
        qs = OrderService._order_queryset(tenant=tenant)
        if status:
            qs = qs.filter(status=status)
        return qs

    @staticmethod
    def list_active(tenant=None) -> QuerySet[Order]:
        return OrderService._order_queryset(tenant=tenant).filter(
            status=Order.Status.OPEN
        )

    @staticmethod
    def get(order_id: UUID, tenant=None) -> Order:
        return get_object_or_404(
            OrderService._order_queryset(tenant=tenant), pk=order_id
        )

    # Creación
    @staticmethod
    @transaction.atomic
    def create(
        table_id: UUID | None = None,
        notes: str = "",
        customer_name: str = "",
        discount_amount: Decimal = Decimal("0.00"),
        source: str = Order.Source.POS,
        tenant=None,
        opened_by=None,
    ) -> Order:
        if table_id:
            tqs = Table.objects.filter(pk=table_id, is_active=True)
            if tenant is not None:
                tqs = tqs.filter(tenant=tenant)
            else:
                # QR and table-bound orders belong to the table's restaurant.
                tenant = (
                    Table.objects.filter(pk=table_id)
                    .values_list("tenant", flat=True)
                    .first()
                )
            tqs.update(status=Table.Status.OCCUPIED)
        return Order.objects.create(
            table_id=table_id,
            customer_name=customer_name,
            notes=notes,
            discount_amount=discount_amount,
            source=source,
            tenant_id=tenant.pk if hasattr(tenant, "pk") else tenant,
            opened_by=opened_by,
        )

    @staticmethod
    @transaction.atomic
    def create_from_items(
        table_id: UUID,
        items: list[tuple[UUID, int]],
        notes: str = "",
        source: str = Order.Source.POS,
    ) -> Order:
        order = Order.objects.filter(
            table_id=table_id,
            status=Order.Status.OPEN,
            source=source,
        ).first()
        if order is None:
            order = OrderService.create(table_id=table_id, notes=notes, source=source)
        for product_id, quantity in items:
            OrderService.add_item(order.pk, product_id, quantity, "")
        return OrderService.checkout(order.pk)

    @staticmethod
    @transaction.atomic
    def create_from_cart_lines(
        table_id: UUID,
        lines: list[dict],
        notes: str = "",
        source: str = Order.Source.QR,
        force_new: bool = False,
    ) -> Order:
        order = None
        if not force_new:
            order = Order.objects.filter(
                table_id=table_id,
                status=Order.Status.OPEN,
                source=source,
            ).first()
        if order is None:
            order = OrderService.create(
                table_id=table_id,
                notes=notes,
                source=source,
            )
        OrderService.add_cart_lines(order, lines)
        return OrderService.checkout(order.pk)

    @staticmethod
    def add_cart_lines(order: Order, lines: list[dict], tenant=None) -> None:
        """Add session-cart lines (product + option values) to an open order."""
        for line in lines:
            raw_product_id = line.get("product_id")
            quantity = min(int(line.get("quantity", 1)), 99)
            option_value_ids = line.get("option_value_ids", [])
            try:
                product_id = UUID(str(raw_product_id))
            except (TypeError, ValueError) as exc:
                raise ValueError("Producto inválido en el carrito") from exc
            pqs = Product.objects.filter(pk=product_id)
            if tenant is not None:
                pqs = pqs.filter(tenant=tenant)
            product = pqs.first()
            if product is None:
                raise ValueError("Producto no encontrado")
            selected_options, price_delta = MenuOptionService.validate_selection(
                product,
                option_value_ids,
            )
            base = branch_menu.price_for(product, order.branch)
            unit_price = (base + price_delta).quantize(Decimal("0.01"))
            OrderService.add_item(
                order.pk,
                product.pk,
                quantity,
                "",
                None,
                unit_price,
                selected_options,
                tenant=tenant,
            )

    @staticmethod
    @transaction.atomic
    def create_link_order(
        tenant,
        lines: list[dict],
        *,
        customer_name: str,
        customer_phone: str,
        fulfillment: str,
        delivery_address: str = "",
        notes: str = "",
        client_ip: str | None = None,
    ) -> Order:
        """Order placed from the public link shared on social media.

        No table: the kitchen sees it under the customer's name. A known
        customer (same phone in this tenant) is attached for history/loyalty.
        """
        from gourmet.apps.customers.models import normalize_phone

        if not lines:
            raise ValueError("El carrito está vacío")
        phone = normalize_phone(customer_phone)
        order = Order.objects.create(
            tenant=tenant,
            source=Order.Source.LINK,
            customer_name=customer_name,
            customer_phone=phone,
            fulfillment=fulfillment,
            delivery_address=delivery_address,
            notes=notes,
            client_ip=client_ip,
            customer=Customer.objects.filter(tenant=tenant, phone=phone).first(),
        )
        OrderService.add_cart_lines(order, lines, tenant=tenant)
        return OrderService.checkout(order.pk)

    # Items
    @staticmethod
    @transaction.atomic
    def add_item(
        order_id: UUID,
        product_id: UUID,
        quantity: int,
        notes: str,
        discount_percent: Decimal | None = None,
        unit_price: Decimal | None = None,
        selected_options: list | None = None,
        tenant=None,
    ) -> OrderItem:
        oqs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            oqs = oqs.filter(tenant=tenant)
        order = get_object_or_404(oqs)
        pqs = Product.objects.filter(pk=product_id)
        if tenant is not None:
            pqs = pqs.filter(tenant=tenant)
        product = get_object_or_404(pqs)
        if not product.is_available:
            raise ValueError(f"{product.name} está agotado")
        if not branch_menu.sold_in(product, order.branch):
            raise ValueError(f"{product.name} no se vende en esta sucursal")
        tax_rate = tax_rate_for(product.tax_type, order.tenant)
        final_price = (
            unit_price
            if unit_price is not None
            else branch_menu.price_for(product, order.branch)
        ).quantize(Decimal("0.01"))
        return OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            product_price=final_price,
            quantity=quantity,
            tax_rate=tax_rate,
            discount_percent=discount_percent or Decimal("0.00"),
            notes=notes,
            selected_options=selected_options or [],
        )

    @staticmethod
    def update_item(
        order_id: UUID,
        item_id: UUID,
        quantity: int | None,
        notes: str | None,
        status: str | None = None,
        discount_percent: Decimal | None = None,
        tenant=None,
    ) -> OrderItem:
        qs = OrderItem.objects.filter(
            pk=item_id, order_id=order_id, order__status=Order.Status.OPEN
        )
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        item = get_object_or_404(qs)
        if (
            quantity is not None
            and quantity != item.quantity
            and item.status != OrderItem.Status.PENDING
        ):
            raise ValueError("Solo se puede cambiar la cantidad de un item pendiente")
        if quantity is not None:
            item.quantity = quantity
        if notes is not None:
            item.notes = notes
        if discount_percent is not None:
            item.discount_percent = discount_percent
        item.save()
        return item

    @staticmethod
    @transaction.atomic
    def modify_item(
        order_id: UUID,
        item_id: UUID,
        quantity: int,
        option_value_ids: list,
        tenant=None,
    ) -> OrderItem:
        """Reemplaza cantidad y opciones de un item PENDING y repricia."""
        qs = OrderItem.objects.filter(
            pk=item_id,
            order_id=order_id,
            order__status=Order.Status.OPEN,
            status=OrderItem.Status.PENDING,
        )
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        item = get_object_or_404(qs)
        if item.product is None:
            raise ValueError("El item no tiene producto asociado")
        selected_options, delta = MenuOptionService.validate_selection(
            item.product,
            option_value_ids,
        )
        base = branch_menu.price_for(item.product, item.order.branch)
        unit_price = (base + delta).quantize(Decimal("0.01"))
        item.quantity = quantity
        item.selected_options = selected_options
        item.product_price = unit_price
        item.save(update_fields=["quantity", "selected_options", "product_price"])
        OrderService.checkout(order_id, tenant=tenant)
        return item

    @staticmethod
    @transaction.atomic
    def remove_item(order_id: UUID, item_id: UUID, tenant=None) -> None:
        """Cancelación de mesero: cualquier estado excepto prep served."""
        qs = OrderItem.objects.filter(pk=item_id, order_id=order_id)
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        item = get_object_or_404(qs)
        if item.status == OrderItem.Status.PENDING:
            item.delete()
            return
        requires_prep = bool(item.product and item.product.requires_preparation)
        if item.status == OrderItem.Status.SERVED and requires_prep:
            raise ValueError("Un item servido no puede cancelarse")
        if item.status != OrderItem.Status.READY and item.product_id:
            OrderService._reverse_inventory(
                item.product_id, item.quantity, item.order.branch
            )
        item.status = OrderItem.Status.CANCELLED
        item.save(update_fields=["status"])

    @staticmethod
    @transaction.atomic
    def set_item_status(
        order_id: UUID,
        item_id: UUID,
        status: str,
        actor: str = "kitchen",
        reason: str = "",
        tenant=None,
    ) -> OrderItem:
        """Motor de transiciones por rol con efectos de inventario."""
        qs = OrderItem.objects.select_related("product", "order").filter(
            pk=item_id, order_id=order_id, order__status=Order.Status.OPEN
        )
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        item = get_object_or_404(qs)
        key = (item.status, status)
        if key not in TRANSITIONS:
            raise ValueError(f"Transición no permitida: {item.status} → {status}")
        actors, effect = TRANSITIONS[key]
        if actor not in actors:
            raise ValueError("Tu rol no puede ejecutar esta acción")
        requires_prep = bool(item.product and item.product.requires_preparation)
        if key in PREP_ONLY and not requires_prep:
            raise ValueError("Este producto no requiere preparación")
        if key in NO_PREP_ONLY and requires_prep:
            raise ValueError("Acción solo para productos sin preparación")
        if key == ("ready", "cancelled") and not reason:
            raise ValueError("Indica el motivo de la cancelación")

        item.status = status
        if status == OrderItem.Status.PREPARING and not item.started_at:
            item.started_at = timezone.now()
        if reason:
            item.notes = f"{item.notes} | Cancelado: {reason}".strip(" |")
        item.save(update_fields=["status", "started_at", "notes"])

        if effect == "deduct" and item.product:
            OrderService._deduct_inventory(
                item.product, item.quantity, item.order.branch
            )
        elif effect == "reverse" and item.product_id:
            OrderService._reverse_inventory(
                item.product_id, item.quantity, item.order.branch
            )
        elif effect == "waste" and item.product_id:
            OrderService._record_waste(
                item.product_id, item.quantity, reason, item.order.branch
            )
        return item

    @staticmethod
    def set_item_priority(item_id: UUID, priority: int, tenant=None) -> OrderItem:
        qs = OrderItem.objects.filter(pk=item_id)
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        item = get_object_or_404(qs)
        item.priority = priority
        item.save(update_fields=["priority"])
        return item

    # Totales y pagos
    @staticmethod
    @transaction.atomic
    def checkout(order_id: UUID, tenant=None) -> Order:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        items = (
            OrderItem.objects.filter(order=order)
            .exclude(status=OrderItem.Status.CANCELLED)
            .select_related("product")
        )
        discount_total = Decimal("0.00")
        lines: list[tuple[OrderItem, Decimal]] = []
        for item in items:
            if item.product_price is not None:
                line_total = item.product_price * item.quantity
                discount_amt = line_total * (item.discount_percent / Decimal("100"))
                discount_total += discount_amt
                lines.append((item, line_total - discount_amt))

        promotion, promo_amount = best_promotion(order, lines)
        net_before = sum((total for _, total in lines), Decimal("0"))
        points_amount = Decimal("0")
        if order.points_redeemed and order.customer_id:
            points_amount = min(
                points_value(order.tenant, order.points_redeemed),
                net_before - promo_amount,
            )
        promo_amount += points_amount
        # Spread the promotion over the lines so each keeps its own tax rate.
        factor = (
            (net_before - promo_amount) / net_before if net_before else Decimal("1")
        )
        subtotal = net_before - promo_amount
        tax_total = sum(
            (total * factor * item.tax_rate for item, total in lines), Decimal("0")
        )
        order.promotion = promotion
        order.points_discount = points_amount.quantize(Decimal("0.01"))
        order.discount_amount = (discount_total + promo_amount).quantize(
            Decimal("0.01")
        )
        order.subtotal = subtotal.quantize(Decimal("0.01"))
        order.total = (subtotal + tax_total).quantize(Decimal("0.01"))
        order.save(
            update_fields=[
                "promotion",
                "points_discount",
                "discount_amount",
                "subtotal",
                "total",
            ]
        )
        return OrderService.get(order.pk, tenant=tenant)

    @staticmethod
    @transaction.atomic
    def pay(
        order_id: UUID,
        method: str,
        amount: Decimal,
        reference: str,
        tip: Decimal | None = None,
        tenant=None,
    ) -> Payment:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs.select_related("customer"))
        if amount <= 0:
            raise ValueError("Payment amount must be positive")
        if method == Payment.Method.CREDIT:
            from gourmet.apps.customers.credit import can_charge

            if order.customer is not None:
                Customer.objects.select_for_update().get(pk=order.customer.pk)
            reason = can_charge(order.customer, amount)
            if reason:
                raise ValueError(reason)
            if tip:
                raise ValueError("La propina no se puede dejar a crédito")
        return Payment.objects.create(
            order=order,
            method=method,
            amount=amount,
            reference=reference,
            tip=tip or Decimal("0.00"),
        )

    # Estado de la orden / mesa
    @staticmethod
    def pickup_queue(tenant, limit: int = 12) -> dict[str, list[Order]]:
        """Open orders without a table (takeaway, link), split for the TV.

        Preparing: something still pending or in the kitchen. Ready: the
        kitchen finished and at least one item waits to be handed over.
        Orders leave the board once everything is served.
        """
        orders = (
            Order.objects.filter(
                tenant=tenant, status=Order.Status.OPEN, table__isnull=True
            )
            .prefetch_related("items")
            .order_by("created_at")
        )
        preparing: list[Order] = []
        ready: list[Order] = []
        for order in orders:
            states = {
                i.status
                for i in order.items.all()
                if i.status != OrderItem.Status.CANCELLED
            }
            if states & {OrderItem.Status.PENDING, OrderItem.Status.PREPARING}:
                preparing.append(order)
            elif OrderItem.Status.READY in states:
                ready.append(order)
        return {"preparing": preparing[:limit], "ready": ready[-limit:][::-1]}

    @staticmethod
    def order_progress(order: Order) -> int:
        ranks = [
            OrderService.STATE_RANK.get(item.status, 0)
            for item in order.items.exclude(status=OrderItem.Status.CANCELLED)
        ]
        return max(ranks) if ranks else -1

    @staticmethod
    def apply_coupon(order_id: UUID, code: str, tenant=None) -> Order:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        code = code.strip()
        if code and find_coupon(code, order.tenant) is None:
            raise ValueError("Cupón inválido, vencido o agotado")
        order.coupon_code = code
        order.save(update_fields=["coupon_code"])
        return OrderService.checkout(order.pk, tenant=tenant)

    @staticmethod
    def confirm_promotion(order_id: UUID, promotion_id, tenant=None) -> Order:
        """Staff verified the customer action (e.g. follows us); None removes it."""
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        promo = None
        if promotion_id:
            promo = (
                Promotion.objects.filter(
                    pk=promotion_id, is_active=True, tenant=order.tenant
                )
                .exclude(requirement="")
                .first()
            )
            if promo is None:
                raise ValueError("Promoción no disponible")
        order.confirmed_promotion = promo
        order.save(update_fields=["confirmed_promotion"])
        return OrderService.checkout(order.pk, tenant=tenant)

    @staticmethod
    def set_guests(order_id: UUID, guests: int, tenant=None) -> Order:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        order.guests = max(0, min(int(guests), 999))
        order.save(update_fields=["guests"])
        return OrderService.checkout(order.pk, tenant=tenant)

    @staticmethod
    def redeem_points(order_id: UUID, points: int, tenant=None) -> Order:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs.select_related("customer"))
        if order.customer is None:
            raise ValueError("Asigna un cliente a la orden para canjear puntos")
        if points < 0 or points > order.customer.points:
            raise ValueError(f"El cliente tiene {order.customer.points} puntos")
        order.points_redeemed = points
        order.save(update_fields=["points_redeemed"])
        return OrderService.checkout(order.pk, tenant=tenant)

    @staticmethod
    def can_customer_add(order: Order) -> bool:
        return order.status == Order.Status.OPEN and (
            OrderService.order_progress(order)
            <= OrderService.STATE_RANK[OrderItem.Status.PREPARING]
        )

    @staticmethod
    def can_staff_add(order: Order) -> bool:
        return order.status == Order.Status.OPEN

    @staticmethod
    def is_order_paid(order: Order) -> bool:
        total_paid = sum((p.amount for p in order.payments.all()), Decimal("0.00"))
        return total_paid >= order.total and order.total > 0

    @staticmethod
    def table_bill(table_id: UUID, tenant=None) -> dict:
        """Cuenta unificada: suma de todas las órdenes abiertas de la mesa."""
        oqs = Order.objects.filter(table_id=table_id, status=Order.Status.OPEN)
        if tenant is not None:
            oqs = oqs.filter(tenant=tenant)
        orders = (
            oqs.select_related("table")
            .prefetch_related("items", "payments")
            .order_by("created_at")
        )
        rows: list[dict] = []
        total = Decimal("0.00")
        paid = Decimal("0.00")
        for order in orders:
            order_paid = sum((p.amount for p in order.payments.all()), Decimal("0.00"))
            rows.append(
                {
                    "order": order,
                    "paid": order_paid,
                    "remaining": max(order.total - order_paid, Decimal("0.00")),
                }
            )
            total += order.total
            paid += order_paid
        return {
            "orders": rows,
            "total": total,
            "paid": paid,
            "remaining": max(total - paid, Decimal("0.00")),
        }

    # Cocina / entrega
    @staticmethod
    def list_kitchen(tenant=None) -> QuerySet[OrderItem]:
        """KDS: solo items prep en pending/preparing/ready."""
        qs = OrderItem.objects.filter(
            status__in=(
                OrderItem.Status.PENDING,
                OrderItem.Status.PREPARING,
                OrderItem.Status.READY,
            )
        )
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        return (
            qs.exclude(product__requires_preparation=False)
            .select_related("order", "order__table", "product")
            .order_by("priority", "created_at")
        )

    @staticmethod
    def list_kitchen_ready(tenant=None) -> QuerySet[OrderItem]:
        """Items READY de cocina (lista separada por si se requiere)."""
        qs = OrderItem.objects.filter(status=OrderItem.Status.READY)
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        return (
            qs.exclude(product__requires_preparation=False)
            .select_related("order", "order__table", "product")
            .order_by("updated_at")
        )

    @staticmethod
    def list_to_serve(tenant=None) -> QuerySet[OrderItem]:
        """Mesero: ready prep + pending no-prep de órdenes abiertas."""
        qs = OrderItem.objects.filter(order__status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(order__tenant=tenant)
        return (
            qs.filter(
                models.Q(
                    status=OrderItem.Status.READY,
                    product__requires_preparation=True,
                )
                | models.Q(
                    status=OrderItem.Status.PENDING,
                    product__requires_preparation=False,
                )
            )
            .select_related("order", "order__table", "product")
            .order_by("order__table__code", "created_at")
        )

    # Cierre / liberación de mesa
    @staticmethod
    def _release_table_if_free(table_id: UUID | None) -> None:
        if not table_id:
            return
        still_open = Order.objects.filter(
            table_id=table_id, status=Order.Status.OPEN
        ).exists()
        if not still_open:
            Table.objects.filter(pk=table_id).update(status=Table.Status.AVAILABLE)

    @staticmethod
    @transaction.atomic
    def close(order_id: UUID, force: bool = False, tenant=None) -> Order:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        if not force:
            active = (
                OrderItem.objects.filter(order=order)
                .exclude(
                    status__in=(
                        OrderItem.Status.SERVED,
                        OrderItem.Status.CANCELLED,
                    )
                )
                .exists()
            )
            if active:
                raise ValueError("No se puede cerrar: hay items sin servir o cancelar")
        order.status = Order.Status.CLOSED
        order.closed_at = timezone.now()
        order.save(update_fields=["status", "closed_at"])
        if order.promotion_id:
            Promotion.objects.filter(pk=order.promotion_id).update(
                uses=models.F("uses") + 1
            )
        settle_loyalty(order)
        OrderService._release_table_if_free(order.table_id)
        OrderService._create_invoice(order)
        return OrderService.get(order.pk, tenant=tenant)

    @staticmethod
    @transaction.atomic
    def cancel(order_id: UUID, tenant=None) -> Order:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        order.status = Order.Status.CANCELLED
        order.closed_at = timezone.now()
        order.save(update_fields=["status", "closed_at"])
        items = OrderItem.objects.filter(order=order).exclude(
            status=OrderItem.Status.CANCELLED
        )
        for item in items:
            if item.product_id and item.status in (
                OrderItem.Status.PREPARING,
                OrderItem.Status.READY,
                OrderItem.Status.SERVED,
            ):
                OrderService._reverse_inventory(
                    item.product_id, item.quantity, item.order.branch
                )
        items.update(status=OrderItem.Status.CANCELLED)
        OrderService._release_table_if_free(order.table_id)
        return OrderService.get(order.pk, tenant=tenant)

    @staticmethod
    @transaction.atomic
    def set_table(order_id: UUID, table_id: UUID | None, tenant=None) -> Order:
        """Reasignación explícita. Una mesa puede tener varias órdenes."""
        qs = Order.objects.filter(pk=order_id, status=Order.Status.OPEN)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        if order.table_id == table_id:
            return order
        previous_table_id = order.table_id
        order.table_id = table_id
        order.save(update_fields=["table_id"])
        if table_id:
            tqs = Table.objects.filter(pk=table_id, is_active=True)
            if tenant is not None:
                tqs = tqs.filter(tenant=tenant)
            tqs.update(status=Table.Status.OCCUPIED)
        OrderService._release_table_if_free(previous_table_id)
        return OrderService.get(order.pk, tenant=tenant)

    @staticmethod
    @transaction.atomic
    def reopen(order_id: UUID, tenant=None) -> Order:
        qs = Order.objects.filter(pk=order_id, status=Order.Status.CLOSED)
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        order = get_object_or_404(qs)
        order.status = Order.Status.OPEN
        order.closed_at = None
        order.save(update_fields=["status", "closed_at"])
        if order.table_id:
            Table.objects.filter(pk=order.table_id).update(status=Table.Status.OCCUPIED)
        return OrderService.get(order.pk, tenant=tenant)

    @staticmethod
    @transaction.atomic
    def auto_close_due_tables() -> int:
        """Cierra órdenes pagadas y totalmente servidas tras N minutos."""
        minutes = getattr(settings, "AUTO_CLOSE_MINUTES", 30)
        cutoff = timezone.now() - timedelta(minutes=minutes)
        closed = 0
        orders = Order.objects.filter(status=Order.Status.OPEN).prefetch_related(
            "items", "payments"
        )
        for order in orders:
            if not OrderService.is_order_paid(order):
                continue
            active = order.items.exclude(
                status__in=(
                    OrderItem.Status.SERVED,
                    OrderItem.Status.CANCELLED,
                )
            ).exists()
            if active:
                continue
            last_activity = order.updated_at
            for item in order.items.all():
                if item.updated_at > last_activity:
                    last_activity = item.updated_at
            for payment in order.payments.all():
                if payment.created_at > last_activity:
                    last_activity = payment.created_at
            if last_activity <= cutoff:
                OrderService.close(order.pk, force=True)
                closed += 1
        return closed

    @staticmethod
    def _create_invoice(order: Order) -> None:
        items_xml = "".join(
            f"<item><name>{i.product_name}</name><qty>{i.quantity}</qty>"
            f"<price>{i.product_price}</price><tax>{i.tax_rate}</tax></item>"
            for i in order.items.exclude(status=OrderItem.Status.CANCELLED)
        )
        xml = (
            f"<invoice><id>{order.pk}</id>"
            f"<date>{order.closed_at or order.created_at}</date>"
            f"<subtotal>{order.subtotal}</subtotal><total>{order.total}</total>"
            f"{items_xml}</invoice>"
        )
        cufe = hashlib.sha256(xml.encode()).hexdigest().upper()
        Invoice.objects.create(
            order=order, xml=xml, cufe=cufe, status=Invoice.Status.PENDING
        )

    # Inventario
    @staticmethod
    def _deduct_inventory(product: Product, quantity: int, branch: Any) -> None:
        """Take the recipe's ingredients from the branch that cooks the order."""
        recipes = ProductRecipe.objects.filter(product=product).select_related("item")
        for recipe in recipes:
            needed = recipe.quantity * quantity
            if not stock_levels.take(recipe.item, needed, branch, "cocina:preparado"):
                logger.warning(
                    "Insufficient stock for %s: have %s, need %s",
                    recipe.item.name,
                    stock_levels.stock_of(recipe.item, branch),
                    needed,
                )

    @staticmethod
    def _record_waste(
        product_id: UUID, quantity: int, reason: str = "", branch: Any = None
    ) -> None:
        """Ingredients were already deducted when cooking; log them as waste."""
        recipes = ProductRecipe.objects.filter(product_id=product_id).select_related(
            "item"
        )
        for recipe in recipes:
            InventoryMovement.objects.create(
                item=recipe.item,
                type=InventoryMovement.Type.WASTE,
                quantity=recipe.quantity * quantity,
                reference=f"merma:{reason}"[:100],
                branch=branch,
            )

    @staticmethod
    def _reverse_inventory(product_id: UUID, quantity: int, branch: Any) -> None:
        recipes = ProductRecipe.objects.filter(product_id=product_id).select_related(
            "item"
        )
        for recipe in recipes:
            stock_levels.add(
                recipe.item, recipe.quantity * quantity, branch, "order:reverse"
            )

    # División de cuentas
    @staticmethod
    @transaction.atomic
    def split_by_items(order_id: UUID, splits_data: list[dict]) -> list[BillSplit]:
        order = get_object_or_404(Order, pk=order_id)
        items_qs = OrderItem.objects.filter(order=order).exclude(
            status=OrderItem.Status.CANCELLED,
        )
        items_by_id: dict[UUID, OrderItem] = {i.pk: i for i in items_qs}
        normalized: list[tuple[str, list[tuple[UUID, int]]]] = []
        for split_data in splits_data:
            items: list[tuple[UUID, int]] = []
            for item_data in split_data["items"]:
                oi_id = item_data["order_item_id"]
                if not isinstance(oi_id, UUID):
                    try:
                        oi_id = UUID(str(oi_id))
                    except (TypeError, ValueError) as e:
                        raise ValueError(f"Invalid order item id: {oi_id}") from e
                if oi_id not in items_by_id:
                    raise ValueError(f"Order item {oi_id} not found in order")
                items.append((oi_id, item_data["quantity"]))
            normalized.append((split_data["label"], items))
        allocated: dict[UUID, int] = defaultdict(int)
        for _, items in normalized:
            for oi_id, quantity in items:
                allocated[oi_id] += quantity
        for oi_id, total_qty in allocated.items():
            order_item = items_by_id[oi_id]
            if total_qty > order_item.quantity:
                raise ValueError(
                    f"Total split quantity {total_qty} for "
                    f"item '{order_item.product_name}' exceeds "
                    f"order quantity {order_item.quantity}"
                )
        splits: list[BillSplit] = []
        for label, items in normalized:
            split = BillSplit.objects.create(
                order=order,
                label=label,
                method=BillSplit.Method.BY_ITEMS,
            )
            amount = Decimal("0.00")
            for oi_id, quantity in items:
                order_item = items_by_id[oi_id]
                BillSplitItem.objects.create(
                    split=split,
                    order_item=order_item,
                    quantity=quantity,
                )
                line_total = order_item.product_price * quantity
                disc_pct = order_item.discount_percent / Decimal("100")
                discount_amt = line_total * disc_pct
                line_after = line_total - discount_amt
                amount += line_after * (Decimal("1") + order_item.tax_rate)
            split.amount = amount.quantize(Decimal("0.01"))
            split.save(update_fields=["amount"])
            splits.append(split)
        return splits

    @staticmethod
    @transaction.atomic
    def split_by_percentage(
        order_id: UUID, percentages_data: list[dict]
    ) -> list[BillSplit]:
        order = get_object_or_404(Order, pk=order_id)
        total_pct = sum(Decimal(str(d["percentage"])) for d in percentages_data)
        if total_pct != Decimal("100.00"):
            raise ValueError("Percentages must sum to 100")
        splits: list[BillSplit] = []
        # Last split absorbs the rounding remainder so the parts sum to
        # order.total exactly (same approach as split_equal).
        remaining = order.total
        last = len(percentages_data) - 1
        for i, data in enumerate(percentages_data):
            pct = Decimal(str(data["percentage"]))
            if i == last:
                amount = remaining
            else:
                amount = (order.total * pct / Decimal("100")).quantize(Decimal("0.01"))
            remaining -= amount
            split = BillSplit.objects.create(
                order=order,
                label=data["label"],
                method=BillSplit.Method.BY_PERCENTAGE,
                percentage=pct,
                amount=amount,
            )
            splits.append(split)
        return splits

    @staticmethod
    @transaction.atomic
    def split_equal(
        order_id: UUID, n_splits: int, labels: list[str]
    ) -> list[BillSplit]:
        order = get_object_or_404(Order, pk=order_id)
        if n_splits < 2:
            raise ValueError("Must have at least 2 splits")
        if len(labels) != n_splits:
            raise ValueError("Number of labels must match splits")
        base_amount = (order.total / Decimal(n_splits)).quantize(Decimal("0.01"))
        splits: list[BillSplit] = []
        remaining = order.total
        for index, label in enumerate(labels):
            amount = remaining if index == n_splits - 1 else base_amount
            remaining -= amount
            split = BillSplit.objects.create(
                order=order,
                label=label,
                method=BillSplit.Method.EQUAL,
                amount=amount,
            )
            splits.append(split)
        return splits

    @staticmethod
    def get_splits(order_id: UUID) -> QuerySet[BillSplit]:
        return BillSplit.objects.filter(order_id=order_id).prefetch_related("items")

    @staticmethod
    @transaction.atomic
    def mark_split_paid(
        split_id: UUID,
        method: str,
        reference: str = "",
        tip: Decimal | None = None,
        order_id: UUID | None = None,
    ) -> BillSplit:
        """Mark a split as paid and create a Payment on the order.

        ``order_id`` scopes the lookup so a split can only be paid through
        its own order's endpoint (prevents cross-order tampering).
        """
        lookup = {"pk": split_id}
        if order_id is not None:
            lookup["order_id"] = order_id
        split = get_object_or_404(BillSplit, **lookup)

        if split.paid:
            raise ValueError("Split is already paid")
        split.paid = True
        split.save(update_fields=["paid"])
        Payment.objects.create(
            order=split.order,
            amount=split.amount,
            method=method,
            reference=reference,
            tip=tip or Decimal("0.00"),
        )
        return split

    @staticmethod
    @transaction.atomic
    def delete_split(split_id: UUID, order_id: UUID | None = None) -> None:
        """Remove a split. ``order_id`` scopes the lookup to its own order."""
        lookup = {"pk": split_id}
        if order_id is not None:
            lookup["order_id"] = order_id
        split = get_object_or_404(BillSplit, **lookup)

        if split.paid:
            raise ValueError("Cannot delete a paid split")
        split.delete()
