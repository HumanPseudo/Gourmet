from __future__ import annotations

from datetime import date

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.branches import company_wide
from gourmet.apps.accounts.tenancy import current_tenant

from .credit import balance as credit_balance
from .credit import customer_statement
from .loyalty import points_value
from .models import normalize_phone
from .services import find_or_create, scoped, with_stats


@role_required("waiter", "admin")
@company_wide
def customer_list(request):
    tenant = current_tenant(request)
    q = request.GET.get("q", "").strip()
    order = request.GET.get("orden", "frecuentes")
    qs = with_stats(scoped(tenant))
    if q:
        digits = normalize_phone(q)
        qs = qs.filter(name__icontains=q) | (
            qs.filter(phone__contains=digits) if digits else qs.none()
        )
    if order == "gasto":
        qs = qs.order_by("-total_spent", "name")
    elif order == "nombre":
        qs = qs.order_by("name")
    else:
        qs = qs.order_by("-visits", "-total_spent", "name")
    if request.method == "POST":
        customer = find_or_create(
            tenant, request.POST.get("phone", ""), request.POST.get("name", "")
        )
        if customer is None:
            messages.error(request, "Escribe un teléfono válido (mínimo 7 dígitos).")
            return redirect("customer_list")
        log_audit(request, "customer.created", customer.phone)
        return redirect("customer_detail", customer_id=customer.pk)
    return render(
        request,
        "pos/customers/customer_list.html",
        {"customers": qs[:200], "q": q, "orden": order},
    )


@role_required("waiter", "admin")
@company_wide
def customer_detail(request, customer_id):
    tenant = current_tenant(request)
    customer = get_object_or_404(with_stats(scoped(tenant)), pk=customer_id)
    if request.method == "POST":
        customer.name = request.POST.get("name", customer.name).strip()[:150]
        customer.email = request.POST.get("email", "").strip()[:254]
        customer.allergies = request.POST.get("allergies", "").strip()[:255]
        try:
            raw_birthday = request.POST.get("birthday", "")
            customer.birthday = (
                date.fromisoformat(raw_birthday) if raw_birthday else None
            )
        except ValueError:
            messages.error(request, "Fecha de cumpleaños inválida")
        customer.notes = request.POST.get("notes", "").strip()
        customer.save()
        log_audit(request, "customer.updated", customer.phone)
        messages.success(request, "Cliente actualizado")
        return redirect("customer_detail", customer_id=customer.pk)
    orders = customer.orders.select_related("table").order_by("-created_at")[:50]
    reservations = customer.reservations.order_by("-reserved_for")[:20]
    return render(
        request,
        "pos/customers/customer_detail.html",
        {
            "customer": customer,
            "orders": orders,
            "reservations": reservations,
            "loyalty": customer.loyalty_entries.select_related("order")[:30],
            "points_value": points_value(customer.tenant, customer.points),
            "statement": customer_statement(customer)[-30:],
            "credit_balance": credit_balance(customer),
        },
    )


@role_required("admin")
@require_POST
@company_wide
def customer_delete(request, customer_id):
    """Erase a customer's personal data (Ley 1581); their orders stay anonymous."""
    customer = get_object_or_404(scoped(current_tenant(request)), pk=customer_id)
    customer.orders.update(customer_name="")
    customer.reservations.update(customer_name="Cliente eliminado", customer_phone="")
    log_audit(request, "customer.deleted", customer.pk.hex[:8])
    customer.delete()
    messages.success(request, "Datos del cliente eliminados")
    return redirect("customer_list")
