"""Cartera: what customers owe us and what we owe suppliers."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.branches import company_wide
from gourmet.apps.accounts.tenancy import current_tenant
from gourmet.apps.inventory import payables
from gourmet.apps.inventory.models import Supplier
from gourmet.apps.ledger import days_since
from gourmet.apps.reservations.views import whatsapp_number

from . import credit
from .services import scoped


def _amount(raw: str | None) -> Decimal | None:
    try:
        value = Decimal((raw or "").replace(",", "."))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _business(tenant) -> str:
    return (
        getattr(tenant, "business_name", "")
        or getattr(tenant, "name", "")
        or settings.BUSINESS_NAME
    )


@role_required("admin")
@company_wide
def accounts_overview(request):
    tenant = current_tenant(request)
    receivable = credit.receivables(scoped(tenant))
    suppliers = Supplier.objects.all()
    if tenant is not None:
        suppliers = suppliers.filter(tenant=tenant)
    payable = payables.payables(suppliers)
    for row in receivable:
        row["days"] = days_since(row["since"])
    for row in payable:
        row["overdue"] = (days_since(row["due"]) or 0) if row["due"] else 0
    return render(
        request,
        "pos/accounts/overview.html",
        {
            "receivable": receivable,
            "payable": payable,
            "total_receivable": sum((r["balance"] for r in receivable), Decimal(0)),
            "total_payable": sum((r["balance"] for r in payable), Decimal(0)),
        },
    )


@role_required("admin")
@require_POST
@company_wide
def customer_credit(request, customer_id):
    """Set the credit limit or register an abono."""
    customer = get_object_or_404(scoped(current_tenant(request)), pk=customer_id)
    action = request.POST.get("action")
    if action == "limit":
        limit = _amount(request.POST.get("credit_limit"))
        if limit is None or limit < 0:
            messages.error(request, "Cupo inválido")
        else:
            customer.credit_limit = limit
            customer.save(update_fields=["credit_limit"])
            log_audit(request, "customer.credit_limit", customer.phone, str(limit))
            messages.success(request, "Cupo de crédito actualizado")
    elif action == "payment":
        amount = _amount(request.POST.get("amount"))
        try:
            if amount is None:
                raise ValueError("Monto inválido")
            credit.register_payment(
                customer,
                amount,
                request.POST.get("method", ""),
                request.POST.get("reference", "").strip(),
                request.user,
            )
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            log_audit(request, "customer.payment", customer.phone, str(amount))
            messages.success(request, "Abono registrado")
    return redirect("customer_detail", customer_id=customer.pk)


@role_required("admin")
@require_POST
@company_wide
def customer_balance_reminder(request, customer_id):
    tenant = current_tenant(request)
    customer = get_object_or_404(scoped(tenant), pk=customer_id)
    owed = credit.balance(customer)
    number = whatsapp_number(customer.phone)
    if owed <= 0 or not number:
        messages.error(request, "El cliente no tiene saldo pendiente o teléfono.")
        return redirect("accounts_overview")
    log_audit(request, "customer.balance_reminder", customer.phone, str(owed))
    text = quote(credit.reminder_text(customer, owed, _business(customer.tenant)))
    return redirect(f"https://wa.me/{number}?text={text}")


@role_required("admin", module="inventory")
@require_POST
def supplier_payment(request, supplier_id):
    tenant = current_tenant(request)
    suppliers = Supplier.objects.all()
    if tenant is not None:
        suppliers = suppliers.filter(tenant=tenant)
    supplier = get_object_or_404(suppliers, pk=supplier_id)
    amount = _amount(request.POST.get("amount"))
    try:
        if amount is None:
            raise ValueError("Monto inválido")
        payables.register_payment(
            supplier,
            amount,
            request.POST.get("method", ""),
            request.POST.get("reference", "").strip(),
            request.user,
        )
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        log_audit(request, "supplier.payment", supplier.name, str(amount))
        messages.success(request, "Pago al proveedor registrado")
    return redirect("supplier_detail", supplier_id=supplier.pk)
