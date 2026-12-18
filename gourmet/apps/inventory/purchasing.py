"""Purchase orders: ordering from suppliers and receiving stock."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import InventoryItem, InventoryMovement, PurchaseOrder

CENT = Decimal("0.01")


def weighted_cost(item: InventoryItem, qty: Decimal, unit_cost: Decimal) -> Decimal:
    """Average cost after adding ``qty`` units bought at ``unit_cost``."""
    stock = max(item.stock, Decimal("0"))
    if item.cost_price is None or stock == 0:
        return unit_cost.quantize(CENT)
    value = stock * item.cost_price + qty * unit_cost
    return (value / (stock + qty)).quantize(CENT)


def mark_ordered(po: PurchaseOrder) -> None:
    if po.status != PurchaseOrder.Status.DRAFT:
        raise ValueError("Solo un borrador se puede marcar como pedido.")
    if not po.lines.exists():
        raise ValueError("Agrega al menos un insumo a la orden.")
    po.status = PurchaseOrder.Status.ORDERED
    po.ordered_at = timezone.now()
    po.save(update_fields=["status", "ordered_at"])


@transaction.atomic
def receive(po: PurchaseOrder, received: dict) -> None:
    """Add received goods to stock and update each item's average cost.

    ``received`` maps line id -> (quantity, unit_cost); missing lines are taken
    as received in full at the ordered cost.
    """
    if po.status not in (PurchaseOrder.Status.DRAFT, PurchaseOrder.Status.ORDERED):
        raise ValueError("Esta orden ya fue recibida o cancelada.")
    lines = list(po.lines.select_related("item").select_for_update())
    if not lines:
        raise ValueError("La orden no tiene insumos.")
    for line in lines:
        qty, cost = received.get(line.pk, (line.quantity, line.unit_cost))
        if qty < 0 or cost < 0:
            raise ValueError("Cantidades y costos no pueden ser negativos.")
        line.received_quantity = qty
        line.unit_cost = cost
        line.save(update_fields=["received_quantity", "unit_cost"])
        if qty == 0:
            continue
        item = InventoryItem.objects.select_for_update().get(pk=line.item_id)
        item.set_cost_price(weighted_cost(item, qty, cost))
        item.stock += qty
        item.save()
        InventoryMovement.objects.create(
            item=item,
            type=InventoryMovement.Type.IN,
            quantity=qty,
            reference=f"compra:{po.short_id}",
        )
    po.status = PurchaseOrder.Status.RECEIVED
    po.received_at = timezone.now()
    po.due_date = timezone.localdate() + timedelta(days=po.supplier.payment_terms_days)
    po.save(update_fields=["status", "received_at", "due_date"])


def cancel(po: PurchaseOrder) -> None:
    if po.status == PurchaseOrder.Status.RECEIVED:
        raise ValueError("Una orden recibida no se puede cancelar.")
    po.status = PurchaseOrder.Status.CANCELLED
    po.save(update_fields=["status"])


def whatsapp_text(po: PurchaseOrder, business: str) -> str:
    lines = [
        f"Hola {po.supplier.contact_name or po.supplier.name}, pedido de {business}:"
    ]
    for line in po.lines.select_related("item"):
        qty = line.quantity.normalize()
        lines.append(f"- {line.item.name}: {qty:f} {line.item.unit}")
    lines.append(f"Orden {po.short_id}. ¡Gracias!")
    return "\n".join(lines)
