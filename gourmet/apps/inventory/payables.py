"""Amounts owed to suppliers (cuentas por pagar)."""

from __future__ import annotations

from decimal import Decimal

from django.urls import reverse

from gourmet.apps.ledger import METHOD_LABELS, ZERO, Line, oldest_unpaid, statement

from .models import PurchaseOrder, Supplier, SupplierPayment


def supplier_statement(supplier: Supplier) -> list[Line]:
    received = supplier.purchase_orders.filter(
        status=PurchaseOrder.Status.RECEIVED
    ).prefetch_related("lines")
    lines = [
        Line(
            when=po.received_at,
            concept=f"Compra OC {po.short_id}"
            + (f" · vence {po.due_date:%d/%m/%Y}" if po.due_date else ""),
            charge=po.total,
            url=reverse("purchase_detail", args=[po.pk]),
        )
        for po in received
    ]
    lines += [
        Line(
            when=p.created_at,
            concept=f"Pago · {METHOD_LABELS.get(p.method, p.method)}"
            + (f" · {p.reference}" if p.reference else ""),
            payment=p.amount,
        )
        for p in supplier.payments.all()
    ]
    return statement(lines)


def balance(supplier: Supplier) -> Decimal:
    lines = supplier_statement(supplier)
    return lines[-1].balance if lines else ZERO


def register_payment(
    supplier: Supplier, amount: Decimal, method: str, reference: str, user
) -> SupplierPayment:
    if amount <= 0:
        raise ValueError("El pago debe ser mayor a cero")
    if method not in METHOD_LABELS:
        raise ValueError("Método de pago inválido")
    owed = balance(supplier)
    if amount > owed:
        raise ValueError(f"El saldo con el proveedor es ${owed:,.0f}".replace(",", "."))
    return SupplierPayment.objects.create(
        supplier=supplier,
        amount=amount,
        method=method,
        reference=reference[:100],
        created_by=user,
    )


def payables(suppliers) -> list[dict]:
    """Suppliers we owe, with the oldest unpaid purchase and its due date."""
    rows = []
    for supplier in suppliers:
        lines = supplier_statement(supplier)
        owed = lines[-1].balance if lines else ZERO
        if owed <= 0:
            continue
        since = oldest_unpaid(lines)
        due = None
        if since is not None:
            po = (
                supplier.purchase_orders.filter(received_at=since)
                .exclude(due_date=None)
                .first()
            )
            due = po.due_date if po else None
        rows.append({"supplier": supplier, "balance": owed, "since": since, "due": due})
    rows.sort(key=lambda r: (r["due"] is None, r["due"] or r["since"]))
    return rows
