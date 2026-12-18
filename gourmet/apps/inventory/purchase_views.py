from __future__ import annotations

from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.tenancy import current_tenant
from gourmet.apps.reservations.views import whatsapp_number

from . import payables, purchasing
from .models import InventoryItem, PurchaseOrder, PurchaseOrderLine, Supplier
from .services import InventoryService

FORM_ROWS = 8


def _scope(qs, request):
    tenant = current_tenant(request)
    return qs.filter(tenant=tenant) if tenant is not None else qs


def _dec(raw: str | None) -> Decimal | None:
    try:
        value = Decimal((raw or "").replace(",", "."))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


@role_required("admin", module="inventory")
def supplier_list(request):
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        if not name:
            messages.error(request, "El proveedor necesita un nombre.")
        else:
            supplier = Supplier.objects.create(
                tenant=current_tenant(request),
                name=name[:150],
                nit=request.POST.get("nit", "").strip()[:30],
                contact_name=request.POST.get("contact_name", "").strip()[:150],
                phone=request.POST.get("phone", "").strip()[:30],
                email=request.POST.get("email", "").strip()[:254],
            )
            log_audit(request, "supplier.created", supplier.name)
            messages.success(request, f"Proveedor «{supplier.name}» creado")
        return redirect("supplier_list")
    suppliers = _scope(Supplier.objects.all(), request).annotate(
        orders=Count(
            "purchase_orders",
            filter=Q(purchase_orders__status=PurchaseOrder.Status.RECEIVED),
        )
    )
    return render(request, "pos/inventory/suppliers.html", {"suppliers": suppliers})


@role_required("admin", module="inventory")
def supplier_detail(request, supplier_id):
    supplier = get_object_or_404(
        _scope(Supplier.objects.all(), request), pk=supplier_id
    )
    if request.method == "POST":
        for field, limit in (
            ("name", 150),
            ("nit", 30),
            ("contact_name", 150),
            ("phone", 30),
            ("email", 254),
        ):
            setattr(supplier, field, request.POST.get(field, "").strip()[:limit])
        supplier.notes = request.POST.get("notes", "").strip()
        terms = request.POST.get("payment_terms_days", "").strip()
        supplier.payment_terms_days = int(terms) if terms.isdigit() else 0
        supplier.is_active = request.POST.get("is_active") == "on"
        if not supplier.name:
            messages.error(request, "El proveedor necesita un nombre.")
        else:
            supplier.save()
            messages.success(request, "Proveedor actualizado")
        return redirect("supplier_detail", supplier_id=supplier.pk)
    orders = supplier.purchase_orders.prefetch_related("lines")
    statement = payables.supplier_statement(supplier)
    received_total = sum(
        (po.total for po in orders if po.status == PurchaseOrder.Status.RECEIVED),
        Decimal("0"),
    )
    return render(
        request,
        "pos/inventory/supplier_detail.html",
        {
            "supplier": supplier,
            "orders": orders,
            "received_total": received_total,
            "statement": statement[-30:],
            "balance": statement[-1].balance if statement else Decimal("0"),
        },
    )


@role_required("admin", module="inventory")
def purchase_list(request):
    tenant = current_tenant(request)
    items = _scope(InventoryItem.objects.all(), request).order_by("name")
    suppliers = _scope(Supplier.objects.filter(is_active=True), request)
    if request.method == "POST":
        supplier = suppliers.filter(pk=request.POST.get("supplier") or None).first()
        rows = []
        for i in range(FORM_ROWS):
            item_id = request.POST.get(f"item_{i}")
            qty = _dec(request.POST.get(f"qty_{i}"))
            cost = _dec(request.POST.get(f"cost_{i}"))
            if not item_id:
                continue
            item = items.filter(pk=item_id).first()
            if item is None or qty is None or qty <= 0 or cost is None or cost < 0:
                messages.error(
                    request, f"Revisa la fila {i + 1}: insumo, cantidad y costo."
                )
                return redirect("purchase_list")
            rows.append((item, qty, cost))
        if supplier is None:
            messages.error(request, "Elige un proveedor.")
        elif not rows:
            messages.error(request, "Agrega al menos un insumo.")
        else:
            po = PurchaseOrder.objects.create(
                tenant=tenant,
                supplier=supplier,
                notes=request.POST.get("notes", "").strip(),
                created_by=request.user,
            )
            PurchaseOrderLine.objects.bulk_create(
                PurchaseOrderLine(purchase_order=po, item=item, quantity=q, unit_cost=c)
                for item, q, c in rows
            )
            log_audit(request, "purchase.created", po.short_id, supplier.name)
            return redirect("purchase_detail", po_id=po.pk)
        return redirect("purchase_list")

    # Suggest what to buy: items at or below their minimum stock.
    suggestions = [
        {
            "item": item,
            "qty": max(item.min_stock * 2 - item.stock, Decimal("1")),
            "cost": item.cost_price,
        }
        for item in InventoryService.low_stock_items(tenant=tenant).order_by("name")
    ][:FORM_ROWS]
    rows = suggestions + [{} for _ in range(FORM_ROWS - len(suggestions))]
    orders = (
        _scope(PurchaseOrder.objects.all(), request)
        .select_related("supplier")
        .prefetch_related("lines")[:100]
    )
    return render(
        request,
        "pos/inventory/purchases.html",
        {
            "orders": orders,
            "suppliers": suppliers,
            "items": items,
            "rows": [(i, row) for i, row in enumerate(rows)],
            "suggested": len(suggestions),
        },
    )


def _po(request, po_id) -> PurchaseOrder:
    return get_object_or_404(
        _scope(PurchaseOrder.objects.select_related("supplier"), request), pk=po_id
    )


@role_required("admin", module="inventory")
def purchase_detail(request, po_id):
    po = _po(request, po_id)
    lines = po.lines.select_related("item")
    return render(
        request, "pos/inventory/purchase_detail.html", {"po": po, "lines": lines}
    )


@role_required("admin", module="inventory")
@require_POST
def purchase_action(request, po_id, action):
    po = _po(request, po_id)
    try:
        if action == "order":
            purchasing.mark_ordered(po)
            messages.success(request, "Orden marcada como pedida")
        elif action == "receive":
            received = {}
            for line in po.lines.all():
                qty = _dec(request.POST.get(f"qty_{line.pk}"))
                cost = _dec(request.POST.get(f"cost_{line.pk}"))
                if qty is None or cost is None:
                    raise ValueError("Revisa cantidades y costos recibidos.")
                received[line.pk] = (qty, cost)
            purchasing.receive(po, received)
            messages.success(request, "Mercancía recibida: stock y costos actualizados")
        elif action == "cancel":
            purchasing.cancel(po)
            messages.success(request, "Orden cancelada")
        else:
            raise ValueError("Acción desconocida")
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        log_audit(request, f"purchase.{action}", po.short_id)
    return redirect("purchase_detail", po_id=po.pk)


@role_required("admin", module="inventory")
@require_POST
def purchase_whatsapp(request, po_id):
    po = _po(request, po_id)
    number = whatsapp_number(po.supplier.phone)
    if not number:
        messages.error(request, "El proveedor no tiene teléfono.")
        return redirect("purchase_detail", po_id=po.pk)
    business = (
        getattr(po.tenant, "business_name", "")
        or getattr(po.tenant, "name", "")
        or settings.BUSINESS_NAME
    )
    text = quote(purchasing.whatsapp_text(po, business))
    return redirect(f"https://wa.me/{number}?text={text}")
