"""Credit sales (cuentas por cobrar) for customers."""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Sum
from django.urls import reverse

from gourmet.apps.ledger import METHOD_LABELS, ZERO, Line, oldest_unpaid, statement

from .models import Customer, CustomerPayment


def _charges(customer: Customer):
    from gourmet.apps.orders.models import Payment

    # Credit is the company's: a sale on credit in any branch counts.
    return Payment._base_manager.filter(
        method=Payment.Method.CREDIT, order__customer=customer
    ).select_related("order")


def balance(customer: Customer) -> Decimal:
    charged = _charges(customer).aggregate(s=Sum("amount"))["s"] or ZERO
    paid = customer.credit_payments.aggregate(s=Sum("amount"))["s"] or ZERO
    return (charged - paid).quantize(Decimal("0.01"))


def can_charge(customer: Customer | None, amount: Decimal) -> str | None:
    """None if ``amount`` fits the customer's credit, else the reason."""
    if customer is None:
        return "Asigna un cliente a la orden para vender a crédito"
    if customer.credit_limit <= 0:
        return f"{customer.name} no tiene cupo de crédito"
    available = customer.credit_limit - balance(customer)
    if amount > available:
        return f"Cupo disponible de {customer.name}: ${available:,.0f}".replace(
            ",", "."
        )
    return None


def customer_statement(customer: Customer) -> list[Line]:
    lines = [
        Line(
            when=p.created_at,
            concept=f"Venta a crédito · orden {str(p.order_id)[:8]}",
            charge=p.amount,
            url=reverse("order_detail", args=[p.order_id]),
        )
        for p in _charges(customer)
    ]
    lines += [
        Line(
            when=p.created_at,
            concept=f"Abono · {METHOD_LABELS.get(p.method, p.method)}"
            + (f" · {p.reference}" if p.reference else ""),
            payment=p.amount,
        )
        for p in customer.credit_payments.all()
    ]
    return statement(lines)


def register_payment(
    customer: Customer, amount: Decimal, method: str, reference: str, user
) -> CustomerPayment:
    if amount <= 0:
        raise ValueError("El abono debe ser mayor a cero")
    if method not in METHOD_LABELS:
        raise ValueError("Método de pago inválido")
    owed = balance(customer)
    if amount > owed:
        raise ValueError(f"El saldo pendiente es ${owed:,.0f}".replace(",", "."))
    return CustomerPayment.objects.create(
        customer=customer,
        amount=amount,
        method=method,
        reference=reference[:100],
        created_by=user,
    )


def receivables(customers) -> list[dict]:
    """Customers that owe money, oldest debt first."""
    rows = []
    for customer in customers.filter(orders__payments__method="credit").distinct():
        lines = customer_statement(customer)
        owed = lines[-1].balance if lines else ZERO
        if owed > 0:
            rows.append(
                {"customer": customer, "balance": owed, "since": oldest_unpaid(lines)}
            )
    rows.sort(key=lambda r: r["since"])
    return rows


def reminder_text(customer: Customer, owed: Decimal, business: str) -> str:
    amount = f"${owed:,.0f}".replace(",", ".")
    return (
        f"Hola {customer.name}, te escribimos de {business}. "
        f"Tienes un saldo pendiente de {amount}. "
        "Puedes pasar a abonar o responder este mensaje. ¡Gracias!"
    )
