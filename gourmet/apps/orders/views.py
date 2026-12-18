import csv
import hashlib
import io
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import qrcode  # type: ignore
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone as django_tz
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.branch_views import branch_report
from gourmet.apps.accounts.models import User
from gourmet.apps.accounts.tenancy import current_tenant as _tenant
from gourmet.apps.menu import branch_menu
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.menu.services import (
    MenuAvailabilityService,
    MenuOptionService,
)
from gourmet.apps.tables.models import Table, TableLayout
from gourmet.apps.tables.services import TableService

from .models import DailyClose, Invoice, Order, OrderItem, Payment, Promotion
from .services import OrderService, charges_tax

# Anonymous QR ordering: cap new orders per table to stop scripted floods.
QR_MAX_ORDERS_PER_WINDOW = 6
QR_WINDOW_MINUTES = 10


def _order_json(order: Order) -> dict:
    total_paid = sum((p.amount for p in order.payments.all()), Decimal("0.00"))
    items = order.items.exclude(status=OrderItem.Status.CANCELLED)
    tax_total = Decimal("0.00")
    for i in items:
        tax_total += i.product_price * i.quantity * i.tax_rate
    return {
        "id": str(order.pk),
        "table_id": str(order.table_id) if order.table_id else None,
        "table_code": order.table.code if order.table else None,
        "customer_name": order.customer_name,
        "status": order.status,
        "subtotal": str(order.subtotal),
        "total": str(order.total),
        "tax_total": str(tax_total.quantize(Decimal("0.01"))),
        "total_paid": str(total_paid),
        "items": [
            {
                "id": str(i.pk),
                "name": i.product_name,
                "price": str(i.product_price),
                "quantity": i.quantity,
                "status": i.status,
                "selected_options": i.selected_options or [],
            }
            for i in items
        ],
    }


def _mins(delta: timedelta) -> int:
    return int(delta.total_seconds() / 60)


@role_required("waiter", "admin")
def pos(request):
    from gourmet.apps.inventory.models import ProductRecipe

    tables = Table.objects.filter(
        is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
    ).order_by("code")
    tax_choices = Product.TaxChoices.choices
    from gourmet.apps.inventory.models import BranchStock
    from gourmet.apps.inventory.stock import branch_for

    tenant = _tenant(request) or getattr(request, "tenant", None)
    branch = branch_for(tenant)
    have = dict(
        BranchStock.objects.filter(
            **({"branch": branch} if branch else {"branch__isnull": True})
        ).values_list("item_id", "stock")
    )
    out_of_stock = set()
    low_stock = set()
    recipes = ProductRecipe.objects.all()
    if tenant is not None:
        recipes = recipes.filter(product__tenant=tenant)
    for r in recipes.iterator():
        stock = have.get(r.item_id, Decimal("0"))
        if stock < r.quantity:
            out_of_stock.add(str(r.product_id))
        elif stock < r.quantity * 5:
            low_stock.add(str(r.product_id))
    out_of_stock.update(
        str(pk)
        for pk in Product.objects.filter(is_available=False).values_list(
            "pk", flat=True
        )
    )
    return render(
        request,
        "pos/terminal/pos.html",
        {
            "tables": tables,
            "tax_choices": tax_choices,
            "out_of_stock_json": list(out_of_stock),
            "low_stock_json": list(low_stock),
        },
    )


def _add_pos_item(order: Order, item: dict) -> OrderItem:
    """Agrega un item de POS validando opciones y recalculando precio en servidor."""
    product = get_object_or_404(Product, pk=item["product_id"])
    option_value_ids = item.get("option_value_ids", [])
    unit_price = None
    selected_options: list = []
    if option_value_ids:
        selected_options, delta = MenuOptionService.validate_selection(
            product, option_value_ids
        )
        base = branch_menu.price_for(product, order.branch)
        unit_price = (base + delta).quantize(Decimal("0.01"))
    return OrderService.add_item(
        order.pk,
        product.pk,
        item.get("quantity", 1),
        item.get("notes", ""),
        Decimal(str(item.get("discount_percent", 0))),
        unit_price=unit_price,
        selected_options=selected_options,
    )


@role_required("waiter", "admin")
@require_POST
def pos_create_order(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError as e:
        return JsonResponse({"error": f"Invalid JSON: {e}"}, status=400)
    try:
        with transaction.atomic():
            order = _create_pos_order(data, request)
        log_audit(request, "order.created", str(order.pk)[:8])
        return JsonResponse(_order_json(order))
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


def _create_pos_order(data: dict, request: HttpRequest) -> Order:
    order = OrderService.create(
        table_id=data.get("table_id"),
        notes=data.get("notes", ""),
        customer_name=data.get("customer_name", ""),
        discount_amount=Decimal(str(data.get("discount_amount", 0))),
        tenant=_tenant(request),
        opened_by=request.user,
    )
    for item in data.get("items", []):
        _add_pos_item(order, item)
    if data.get("checkout", True):
        order = OrderService.checkout(order.pk)
    return order


@role_required("waiter", "admin")
@require_POST
def pos_pay(request, order_id):
    data = json.loads(request.body)
    try:
        payment = OrderService.pay(
            order_id,
            data["method"],
            Decimal(str(data["amount"])),
            data.get("reference", ""),
            Decimal(str(data.get("tip", 0))),
        )
        log_audit(
            request,
            "payment.added",
            f"Order {str(order_id)[:8]}",
            f"{data['method']} ${data['amount']}",
        )
        return JsonResponse(
            {
                "id": str(payment.pk),
                "amount": str(payment.amount),
                "method": payment.method,
                "tip": str(payment.tip),
            }
        )
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)


@role_required("waiter", "admin")
@require_POST
def pos_add_items(request, order_id):
    data = json.loads(request.body)
    order = get_object_or_404(
        Order.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        ).prefetch_related("items"),
        pk=order_id,
        status=Order.Status.OPEN,
    )
    if not OrderService.can_staff_add(order):
        return JsonResponse(
            {"error": "Orden ya servida: crea una nueva orden"},
            status=400,
        )
    try:
        with transaction.atomic():
            for item in data.get("items", []):
                _add_pos_item(order, item)
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)
    log_audit(request, "order.items_added", f"Order {str(order_id)[:8]}")
    order = OrderService.checkout(order.pk)
    return JsonResponse(_order_json(order))


@role_required("waiter", "admin")
@require_POST
def pos_close(request, order_id):
    try:
        OrderService.close(order_id)
        log_audit(request, "order.closed", f"Order {str(order_id)[:8]}")
        return JsonResponse({"status": "closed"})
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)


@role_required("waiter", "admin")
def pos_order_json(request, order_id):
    order = get_object_or_404(
        Order.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        )
        .select_related("table")
        .prefetch_related("items", "payments"),
        pk=order_id,
    )
    return JsonResponse(_order_json(order))


@role_required("waiter", "admin")
@require_POST
def pos_remove_item(request, order_id, item_id):
    try:
        OrderService.remove_item(order_id, item_id)
        order = OrderService.checkout(order_id)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)
    log_audit(request, "order.item_removed", f"Order {str(order_id)[:8]}")
    return JsonResponse(_order_json(order))


@role_required("waiter", "admin")
@require_POST
def pos_set_table(request, order_id):
    data = json.loads(request.body)
    try:
        order = OrderService.set_table(order_id, data.get("table_id") or None)
    except ValueError as e:
        return JsonResponse({"error": str(e)}, status=400)
    log_audit(request, "order.table_changed", f"Order {str(order_id)[:8]}")
    return JsonResponse(_order_json(order))


@role_required("waiter", "admin")
def pos_floor_status(request):
    OrderService.auto_close_due_tables()
    layout = (
        TableLayout.objects.filter(
            is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
        )
        .prefetch_related("items__table")
        .first()
    )
    open_orders_by_table: dict = {}
    for o in (
        Order.objects.filter(
            status=Order.Status.OPEN,
            table_id__isnull=False,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
        .prefetch_related("items", "payments")
        .order_by("created_at")
    ):
        open_orders_by_table.setdefault(o.table_id, []).append(o)

    def _table_json(table, pos_x=None, pos_y=None, shape=None, rotation=None):
        orders = open_orders_by_table.get(table.id, [])
        total = Decimal("0.00")
        paid = Decimal("0.00")
        for o in orders:
            total += o.total
            paid += sum((p.amount for p in o.payments.all()), Decimal("0.00"))
        return {
            "table_id": str(table.id),
            "code": table.code,
            "capacity": table.capacity,
            "status": table.status,
            "order_id": str(orders[-1].pk) if orders else None,
            "order_count": len(orders),
            "bill_total": str(total),
            "bill_paid": str(paid),
            "bill_remaining": str(max(total - paid, Decimal("0.00"))),
            "pos_x": pos_x,
            "pos_y": pos_y,
            "shape": shape,
            "rotation": rotation,
        }

    placed_ids: set = set()
    items = []
    layout_json = None
    if layout:
        layout_json = {"width": layout.width, "height": layout.height}
        for item in layout.items.all():
            placed_ids.add(item.table_id)
            items.append(
                _table_json(
                    item.table, item.pos_x, item.pos_y, item.shape, item.rotation
                )
            )
    unplaced = [
        _table_json(t)
        for t in Table.objects.filter(
            is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
        )
        .exclude(pk__in=placed_ids)
        .order_by("code")
    ]
    no_table_orders = [
        {
            "order_id": str(o.pk),
            "customer_name": o.customer_name,
            "item_count": o.items.exclude(status=OrderItem.Status.CANCELLED).count(),
            "total": str(o.total),
        }
        for o in Order.objects.filter(
            status=Order.Status.OPEN,
            table_id__isnull=True,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        ).order_by("created_at")
    ]
    return JsonResponse(
        {
            "layout": layout_json,
            "items": items,
            "unplaced": unplaced,
            "no_table_orders": no_table_orders,
        }
    )


@role_required("waiter", "admin")
def floor_view(request):
    if request.method == "POST":
        table = get_object_or_404(Table, pk=request.POST.get("table_id"))
        TableService.assign_waiter(table, request.POST.get("waiter_id") or None)
        log_audit(request, "table.waiter_assigned", table.code)
        return redirect("floor_view")

    layout = (
        TableLayout.objects.filter(
            is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
        )
        .prefetch_related("items__table__assigned_waiter")
        .first()
    )
    open_order_by_table = dict(
        Order.objects.filter(
            status=Order.Status.OPEN,
            table_id__isnull=False,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        ).values_list("table_id", "id")
    )

    def _row(table: Table, pos_x=None, pos_y=None, shape=None, rotation=None):
        return {
            "table": table,
            "pos_x": pos_x,
            "pos_y": pos_y,
            "shape": shape,
            "rotation": rotation,
            "order_id": open_order_by_table.get(table.pk),
        }

    placed_ids: set = set()
    positioned = []
    layout_size = None
    if layout:
        layout_size = {"width": layout.width, "height": layout.height}
        for item in layout.items.all():
            placed_ids.add(item.table_id)
            positioned.append(
                _row(item.table, item.pos_x, item.pos_y, item.shape, item.rotation)
            )

    unplaced = [
        _row(t)
        for t in Table.objects.filter(
            is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
        )
        .exclude(pk__in=placed_ids)
        .select_related("assigned_waiter")
        .order_by("code")
    ]

    waiters = User.objects.filter(
        role__name="waiter",
        is_active=True,
        **({"tenant": _tenant(request)} if _tenant(request) else {}),
    ).order_by("name")

    return render(
        request,
        "pos/floor/floor_view.html",
        {
            "layout_size": layout_size,
            "positioned": positioned,
            "unplaced": unplaced,
            "waiters": waiters,
        },
    )


@role_required("waiter", "kitchen", "admin")
def kitchen(request):
    items = list(OrderService.list_kitchen(tenant=_tenant(request)))
    now = datetime.now(UTC)
    pending = preparing = ready = 0
    for i in items:
        i.elapsed = (
            int((now - i.created_at).total_seconds() / 60) if i.created_at else 0
        )
        i.preparing = (
            int((now - i.started_at).total_seconds() / 60) if i.started_at else None
        )
        if i.order.table:
            i.table_code = i.order.table.code
        else:  # takeaway / link: the turn number shown on the queue screen
            i.table_code = f"#{i.order.ticket} {i.order.first_name}".strip()
        if i.status == "pending":
            pending += 1
        elif i.status == "preparing":
            preparing += 1
        elif i.status == "ready":
            ready += 1
    groups: dict[str, list] = {}
    for i in items:
        table = i.table_code or "—"
        groups.setdefault(table, []).append(i)
    return render(
        request,
        "pos/kitchen/kitchen.html",
        {
            "items": items,
            "groups": groups,
            "is_admin": (
                request.user.is_superuser
                or (request.user.role and request.user.role.name == "admin")
            ),
            "pending_count": pending,
            "preparing_count": preparing,
            "ready_count": ready,
        },
    )


@role_required("waiter", "kitchen", "admin")
def order_list(request):
    orders = (
        Order.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        )
        .select_related("table")
        .prefetch_related("items", "payments")
    )
    for o in orders:
        o.total_paid_ = sum(p.amount for p in o.payments.all())
        o.pending_ = o.total - o.total_paid_
    return render(request, "pos/orders/orders.html", {"orders": orders})


@role_required("waiter", "kitchen", "admin")
def order_detail(request, order_id):
    oq = Order.objects.select_related("table").prefetch_related(
        "items__product", "payments"
    )
    if _tenant(request):
        oq = oq.filter(tenant=_tenant(request))
    order = get_object_or_404(oq, pk=order_id)
    total_paid = sum(p.amount for p in order.payments.all())
    return render(
        request,
        "pos/orders/order_detail.html",
        {
            "order": order,
            "total_paid": total_paid,
            "pending": order.total - total_paid,
            "action_promotions": Promotion.objects.filter(
                is_active=True, tenant=order.tenant
            ).exclude(requirement=""),
        },
    )


@role_required("waiter", "admin")
def create_order(request):
    tables = Table.objects.filter(
        is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
    ).order_by("code")
    products = branch_menu.for_branch(
        Product.objects.filter(
            is_available=True,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
        .select_related("category")
        .order_by("category__sort_order", "sort_order", "name"),
        getattr(request, "branch", None),
    )

    if request.method == "POST":
        table_id = request.POST.get("table_id") or None
        notes = request.POST.get("notes", "")
        product_ids = request.POST.getlist("product_id")
        quantities = request.POST.getlist("quantity")

        order = OrderService.create(
            table_id=table_id,
            notes=notes,
            tenant=_tenant(request),
            opened_by=request.user,
        )
        log_audit(request, "order.created", str(order.pk)[:8])

        for pid, qty in zip(product_ids, quantities, strict=False):
            qty = int(qty)
            if qty > 0:
                OrderService.add_item(order.pk, pid, qty, "")

        messages.success(request, f"Orden #{str(order.pk)[:8]} creada")
        return redirect("order_detail", order_id=order.pk)

    return render(
        request,
        "pos/orders/create_order.html",
        {"tables": tables, "products": products},
    )


@role_required("waiter", "admin")
def add_payment(request, order_id):
    get_object_or_404(
        Order.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        ),
        pk=order_id,
        status=Order.Status.OPEN,
    )
    if request.method == "POST":
        method = request.POST["method"]
        amount = Decimal(request.POST["amount"])
        reference = request.POST.get("reference", "")
        try:
            OrderService.pay(order_id, method, amount, reference)
            log_audit(
                request,
                "payment.added",
                f"Order {str(order_id)[:8]}",
                f"{method} ${amount}",
            )
            messages.success(request, "Pago registrado")
        except ValueError as e:
            messages.error(request, str(e))
        return redirect("order_detail", order_id=order_id)


@role_required("waiter", "admin")
def close_order(request, order_id):
    get_object_or_404(
        Order.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        ),
        pk=order_id,
        status=Order.Status.OPEN,
    )
    if request.method == "POST":
        try:
            OrderService.close(order_id)
            log_audit(request, "order.closed", f"Order {str(order_id)[:8]}")
            messages.success(request, "Orden cerrada")
            return redirect("order_list")
        except ValueError as e:
            messages.error(request, str(e))
    return redirect("order_detail", order_id=order_id)


@role_required("admin")
@branch_report
def dashboard(request):
    today = django_tz.localdate()
    desde = request.GET.get("desde", "")
    hasta = request.GET.get("hasta", "")
    if desde and hasta:
        try:
            d = django_tz.datetime(*map(int, desde.split("-")))
            h = django_tz.datetime(*map(int, hasta.split("-")), 23, 59, 59)
            orders = Order.objects.filter(
                created_at__range=(d, h),
                status=Order.Status.CLOSED,
                **({"tenant": _tenant(request)} if _tenant(request) else {}),
            ).prefetch_related("payments", "items")
        except (ValueError, IndexError):
            desde = hasta = ""
            orders = Order.objects.filter(
                created_at__date=today,
                status=Order.Status.CLOSED,
                **({"tenant": _tenant(request)} if _tenant(request) else {}),
            ).prefetch_related("payments", "items")
    else:
        orders = Order.objects.filter(
            created_at__date=today,
            status=Order.Status.CLOSED,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        ).prefetch_related("payments", "items")
        desde = today.isoformat()
        hasta = today.isoformat()

    total_sales = Decimal("0.00")
    total_tax = Decimal("0.00")
    total_tips = Decimal("0.00")
    total_discount = Decimal("0.00")
    by_method: dict[str, Decimal] = {}
    item_count = 0
    top_products: dict[str, int] = {}
    by_category: dict[str, Decimal] = {}
    by_hour: dict[int, int] = {}
    by_waiter: dict[str, Decimal] = {}
    by_branch: dict[str, Decimal] = {}
    product_sales: dict[Any, list] = {}

    orders = orders.select_related("opened_by", "branch").prefetch_related(
        "items__product__category"
    )
    for o in orders:
        hour = django_tz.localtime(o.created_at).hour
        by_hour[hour] = by_hour.get(hour, 0) + 1
        waiter = o.opened_by.email if o.opened_by else "QR / sin asignar"
        by_waiter[waiter] = by_waiter.get(waiter, Decimal("0.00")) + o.total
        branch_name = o.branch.name if o.branch else "Sin sucursal"
        by_branch[branch_name] = by_branch.get(branch_name, Decimal("0.00")) + o.total
        total_sales += o.total
        total_discount += o.discount_amount
        for p in o.payments.all():
            total_tips += p.tip
            by_method[p.method] = by_method.get(p.method, Decimal("0.00")) + p.amount
        for i in o.items.exclude(status=OrderItem.Status.CANCELLED):
            item_count += i.quantity
            tax = i.product_price * i.quantity * i.tax_rate
            total_tax += tax
            name = i.product_name
            top_products[name] = top_products.get(name, 0) + i.quantity
            line_total = i.product_price * i.quantity
            category = (
                i.product.category.name
                if i.product and i.product.category
                else "Sin categoría"
            )
            by_category[category] = (
                by_category.get(category, Decimal("0.00")) + line_total
            )
            if i.product_id:
                entry = product_sales.setdefault(i.product_id, [name, 0, Decimal("0")])
                entry[1] += i.quantity
                entry[2] += line_total

    top_sorted = sorted(top_products.items(), key=lambda x: -x[1])[:10]
    from gourmet.apps.inventory.costing import dish_costs
    from gourmet.apps.menu.models import Product

    costs = dish_costs(
        list(Product.objects.filter(pk__in=list(product_sales))), _tenant(request)
    )
    margins = []
    for pid, (name, qty, revenue) in product_sales.items():
        dish = costs.get(pid)
        if dish is None or dish.total is None:
            continue
        cost = dish.total * qty
        margin_pct = ((revenue - cost) / revenue * 100) if revenue else Decimal("0")
        margins.append(
            {
                "name": name,
                "revenue": revenue.quantize(Decimal("0.01")),
                "cost": cost.quantize(Decimal("0.01")),
                "ingredients": ((dish.ingredients or 0) * qty).quantize(
                    Decimal("0.01")
                ),
                "labor": (dish.labor * qty).quantize(Decimal("0.01")),
                "margin_pct": margin_pct.quantize(Decimal("0.1")),
                "suggested": dish.suggested_price,
            }
        )
    margins.sort(key=lambda m: m["margin_pct"])
    peak_max = max(by_hour.values(), default=0)

    return render(
        request,
        "pos/reports/dashboard.html",
        {
            "today": today,
            "desde": desde,
            "hasta": hasta,
            "order_count": orders.count(),
            "total_sales": total_sales.quantize(Decimal("0.01")),
            "total_tax": total_tax.quantize(Decimal("0.01")),
            "total_tips": total_tips.quantize(Decimal("0.01")),
            "total_discount": total_discount.quantize(Decimal("0.01")),
            "by_method": by_method,
            "item_count": item_count,
            "top_products": top_sorted,
            "by_category": sorted(by_category.items(), key=lambda x: -x[1]),
            "by_waiter": sorted(by_waiter.items(), key=lambda x: -x[1]),
            # Only meaningful in the consolidated view (?sucursal=todas).
            "by_branch": sorted(by_branch.items(), key=lambda x: -x[1])
            if request.report_scope == "todas"
            else [],
            "by_hour": [
                (h, by_hour[h], int(by_hour[h] * 100 / peak_max))
                for h in sorted(by_hour)
            ],
            "margins": margins,
        },
    )


def _close_summary(day: Any, tenant: Any = None) -> dict[str, Any]:
    """Totals for orders closed on ``day``, reconciled against their payments."""
    orders = list(
        Order.objects.filter(
            closed_at__date=day,
            status=Order.Status.CLOSED,
            **({"tenant": tenant} if tenant else {}),
        )
        .select_related("table")
        .prefetch_related("payments", "items")
    )
    zero = Decimal("0.00")
    total_sales = total_tax = total_tips = total_discount = total_paid = zero
    by_method: dict[str, Decimal] = {}
    unpaid: list[dict[str, Any]] = []
    for o in orders:
        total_sales += o.total
        total_discount += o.discount_amount
        paid = zero
        for p in o.payments.all():
            total_tips += p.tip
            paid += p.amount
            by_method[p.method] = by_method.get(p.method, zero) + p.amount
        total_paid += paid
        if paid < o.total:
            unpaid.append({"order": o, "paid": paid, "pending": o.total - paid})
        for i in o.items.all():
            if i.status != OrderItem.Status.CANCELLED:
                total_tax += i.product_price * i.quantity * i.tax_rate
    method_labels: dict[str, str] = {
        Payment.Method.CASH: "Efectivo",
        Payment.Method.CARD: "Tarjeta",
        Payment.Method.TRANSFER: "Transferencia",
        Payment.Method.OTHER: "Otro",
        Payment.Method.CREDIT: "A crédito (por cobrar)",
    }
    from gourmet.apps.customers.models import CustomerPayment

    collections = CustomerPayment.objects.filter(
        created_at__date=day,
        **({"customer__tenant": tenant} if tenant else {}),
    )
    collected = sum((c.amount for c in collections), zero)
    collected_cash = sum(
        (c.amount for c in collections if c.method == Payment.Method.CASH), zero
    )
    cent = Decimal("0.01")
    return {
        "collected": collected.quantize(cent),
        "collected_cash": collected_cash.quantize(cent),
        "order_count": len(orders),
        "total_sales": total_sales.quantize(cent),
        "total_paid": total_paid.quantize(cent),
        "total_cash": (
            by_method.get(Payment.Method.CASH, zero) + collected_cash
        ).quantize(cent),
        "total_tax": total_tax.quantize(cent),
        "total_tips": total_tips.quantize(cent),
        "total_discount": total_discount.quantize(cent),
        "by_method": [
            (method_labels.get(m, m), amount.quantize(cent))
            for m, amount in sorted(by_method.items())
        ],
        "unpaid": unpaid,
        "balanced": not unpaid and total_paid >= total_sales,
    }


def _parse_money(raw: str | None) -> Decimal | None:
    try:
        value = Decimal(raw or "0")
    except InvalidOperation:
        return None
    return value if value.is_finite() and value >= 0 else None


@role_required("admin")
def close_report(request):
    today = django_tz.localdate()
    summary = _close_summary(today, _tenant(request))
    saved = None
    diff = None
    expected_cash = summary["total_cash"]
    if request.method == "POST":
        cash_opening = _parse_money(request.POST.get("cash_opening"))
        cash_counted = _parse_money(request.POST.get("cash_counted"))
        if cash_opening is None or cash_counted is None:
            messages.error(request, "Base y efectivo contado deben ser montos válidos")
        else:
            expected_cash = cash_opening + summary["total_cash"]
            diff = (cash_counted - expected_cash).quantize(Decimal("0.01"))
            saved = DailyClose.objects.create(
                tenant=_tenant(request),
                closed_by=request.user if request.user.is_authenticated else None,
                total_sales=summary["total_sales"],
                total_cash=summary["total_cash"],
                cash_opening=cash_opening,
                cash_counted=cash_counted,
            )
            log_audit(
                request,
                "daily_close.saved",
                f"cash={summary['total_cash']} counted={cash_counted} diff={diff}",
            )
    return render(
        request,
        "pos/reports/close_report.html",
        {
            **summary,
            "today": today,
            "expected_cash": expected_cash,
            "diff": diff,
            "saved": saved,
            "history": DailyClose.objects.filter(
                **({"tenant": _tenant(request)} if _tenant(request) else {})
            )[:20],
        },
    )


SALES_HEADER = [
    "Orden",
    "Fecha",
    "Mesa",
    "Mesero",
    "Subtotal",
    "Descuento",
    "Total",
    "Metodo",
    "Pagado",
    "Propina",
    "Sucursal",
]


def _sales_rows(request: HttpRequest) -> list[list[Any]]:
    """One row per payment (or per order if unpaid) in the requested range."""
    desde = request.GET.get("desde", "")
    hasta = request.GET.get("hasta", "")
    today = django_tz.localdate()
    base = (
        Order.objects.filter(
            status=Order.Status.CLOSED,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
        .select_related("table", "opened_by", "branch")
        .prefetch_related("payments")
        .order_by("created_at")
    )
    try:
        orders = base.filter(
            created_at__date__range=(
                date.fromisoformat(desde),
                date.fromisoformat(hasta),
            )
        )
    except ValueError:
        orders = base.filter(created_at__date=today)
    rows: list[list[Any]] = []
    for o in orders:
        row = [
            str(o.pk)[:8],
            django_tz.localtime(o.created_at).replace(tzinfo=None),
            o.table.code if o.table else "",
            o.opened_by.email if o.opened_by else "",
            o.subtotal,
            o.discount_amount,
            o.total,
        ]
        branch = o.branch.name if o.branch else ""
        payments = list(o.payments.all())
        for p in payments:
            rows.append([*row, p.get_method_display(), p.amount, p.tip, branch])
        if not payments:
            rows.append([*row, "", Decimal("0"), Decimal("0"), branch])
    return rows


@role_required("admin")
@branch_report
def sales_csv(request):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = "attachment; filename=ventas.csv"
    w = csv.writer(response)
    w.writerow(SALES_HEADER)
    w.writerows(_sales_rows(request))
    return response


@role_required("admin")
@branch_report
def sales_xlsx(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas"
    ws.append(SALES_HEADER)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in _sales_rows(request):
        ws.append([float(v) if isinstance(v, Decimal) else v for v in row])
    money = '"$"#,##0'
    for col in "EFGIJ":
        for cell in ws[col][1:]:
            cell.number_format = money
    for cell in ws["B"][1:]:
        cell.number_format = "yyyy-mm-dd hh:mm"
    widths = {"A": 10, "B": 18, "C": 8, "D": 26, "H": 16, "K": 18}
    for col, width in widths.items():
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    response = HttpResponse(
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    )
    response["Content-Disposition"] = "attachment; filename=ventas.xlsx"
    wb.save(response)
    return response


def _cop(value: Decimal) -> str:
    return f"${value:,.0f}".replace(",", ".")


@role_required("admin")
@branch_report
def sales_pdf(request):
    """Same rows as the CSV/XLSX, as an A4 landscape PDF with totals."""
    from fpdf import FPDF

    rows = _sales_rows(request)
    tenant = _tenant(request)
    brand = (
        (tenant.business_name or tenant.name)
        if tenant
        else (settings.BUSINESS_NAME or "Gourmet")
    )
    desde = request.GET.get("desde") or django_tz.localdate().isoformat()
    hasta = request.GET.get("hasta") or desde

    pdf = FPDF(orientation="L", format="A4")
    pdf.set_compression(False)  # small files; keeps totals readable in tests
    pdf.set_title(f"Ventas {desde} a {hasta}")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, brand, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Ventas del {desde} al {hasta}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    widths = [18, 30, 14, 40, 26, 24, 26, 26, 26, 22, 24]
    money_cols = {4, 5, 6, 8, 9}
    pdf.set_font("Helvetica", "", 8)
    with pdf.table(
        col_widths=widths,
        text_align=["LEFT"] * 4 + ["RIGHT"] * 3 + ["LEFT"] + ["RIGHT"] * 2 + ["LEFT"],
        first_row_as_headings=True,
    ) as table:
        table.row(SALES_HEADER)
        for r in rows:
            cells = []
            for i, v in enumerate(r):
                if i in money_cols:
                    cells.append(_cop(Decimal(v or 0)))
                elif isinstance(v, datetime):
                    cells.append(v.strftime("%Y-%m-%d %H:%M"))
                else:
                    cells.append(str(v))
            table.row(cells)

    totals = _sales_totals(rows)
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, f"Órdenes: {totals['orders']}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(
        0, 6, f"Total ventas: {_cop(totals['total'])}", new_x="LMARGIN", new_y="NEXT"
    )
    pdf.cell(
        0, 6, f"Total pagado: {_cop(totals['paid'])}", new_x="LMARGIN", new_y="NEXT"
    )
    pdf.cell(0, 6, f"Propinas: {_cop(totals['tips'])}", new_x="LMARGIN", new_y="NEXT")
    for method, amount in totals["by_method"].items():
        pdf.cell(0, 6, f"{method}: {_cop(amount)}", new_x="LMARGIN", new_y="NEXT")

    response = HttpResponse(bytes(pdf.output()), content_type="application/pdf")
    response["Content-Disposition"] = "attachment; filename=ventas.pdf"
    return response


def _sales_totals(rows: list[list[Any]]) -> dict[str, Any]:
    """Totals of the export rows; an order with several payments counts once."""
    seen: set[str] = set()
    total = paid = tips = Decimal("0")
    by_method: dict[str, Decimal] = {}
    for r in rows:
        if r[0] not in seen:
            seen.add(r[0])
            total += Decimal(r[6] or 0)
        paid += Decimal(r[8] or 0)
        tips += Decimal(r[9] or 0)
        if r[7]:
            by_method[r[7]] = by_method.get(r[7], Decimal("0")) + Decimal(r[8] or 0)
    return {
        "orders": len(seen),
        "total": total,
        "paid": paid,
        "tips": tips,
        "by_method": by_method,
    }


@role_required("admin")
@require_POST
def reopen_order(request, order_id):
    try:
        OrderService.reopen(order_id)
        log_audit(request, "order.reopened", f"Order {str(order_id)[:8]}")
        messages.success(request, "Orden reabierta")
    except ValueError as e:
        messages.error(request, str(e))
    return redirect("order_detail", order_id=order_id)


@role_required("waiter", "admin")
@require_POST
def split_order(request, order_id):
    data = json.loads(request.body)
    item_ids = data.get("item_ids", [])
    if not item_ids:
        return JsonResponse({"error": "No items selected"}, status=400)
    order = get_object_or_404(
        Order.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        ),
        pk=order_id,
        status=Order.Status.OPEN,
    )
    items_to_move = OrderItem.objects.filter(
        pk__in=item_ids,
        order=order,
        status__in=(OrderItem.Status.PENDING,),
    )
    if not items_to_move.exists():
        return JsonResponse({"error": "No movable items selected"}, status=400)
    new_order = Order.objects.create(
        table=order.table,
        notes=f"Split from {str(order.pk)[:8]}",
    )
    # Count before update: the queryset filters on order=order, so after the
    # rows are moved out it would re-evaluate to 0.
    moved = items_to_move.count()
    items_to_move.update(order=new_order)
    OrderService.checkout(new_order.pk)
    # Re-checkout the original too, or its totals still include the moved items.
    OrderService.checkout(order.pk)
    new_order.refresh_from_db()
    log_audit(
        request,
        "order.splitted",
        f"Order {str(order_id)[:8]} → {str(new_order.pk)[:8]}",
    )
    return JsonResponse(
        {
            "new_order_id": str(new_order.pk),
            "moved": moved,
        }
    )


@role_required("waiter", "admin")
def print_receipt(request, order_id):
    oq = Order.objects.select_related("table").prefetch_related(
        "items__product", "payments"
    )
    if _tenant(request):
        oq = oq.filter(tenant=_tenant(request))
    order = get_object_or_404(oq, pk=order_id)
    items = order.items.exclude(status=OrderItem.Status.CANCELLED)
    tax_totals = {}
    for i in items:
        rate_pct = int(i.tax_rate * 100)
        tax = i.product_price * i.quantity * i.tax_rate
        tax_totals[rate_pct] = tax_totals.get(rate_pct, Decimal("0")) + tax
    return render(
        request,
        "pos/print/print_receipt.html",
        {
            "order": order,
            "lines": [(i, i.product_price * i.quantity) for i in items],
            "gross_total": sum(
                (i.product_price * i.quantity for i in items), Decimal("0")
            ),
            "tax_totals": tax_totals,
            "business_name": (order.tenant and order.tenant.business_name)
            or settings.BUSINESS_NAME,
            "business_nit": (order.tenant and order.tenant.business_nit)
            or settings.BUSINESS_NIT,
            "tax_responsible": charges_tax(order.tenant),
            "accepted_invoices": order.invoices.filter(status=Invoice.Status.ACCEPTED),
            "pending": order.total
            - sum((p.amount for p in order.payments.all()), Decimal("0")),
        },
    )


@role_required("waiter", "kitchen", "admin")
def print_kitchen(request, order_id):
    oq = Order.objects.select_related("table").prefetch_related("items__product")
    if _tenant(request):
        oq = oq.filter(tenant=_tenant(request))
    order = get_object_or_404(oq, pk=order_id)
    return render(
        request,
        "pos/print/print_kitchen.html",
        {"order": order, "now": django_tz.now()},
    )


@role_required("admin")
@require_POST
def pos_set_priority(request, item_id):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        data = request.POST
    priority = int(data.get("priority", 0))
    OrderService.set_item_priority(item_id, priority)
    log_audit(request, "item.priority", str(item_id)[:8], f"priority={priority}")
    item = get_object_or_404(
        OrderItem.objects.select_related("order__table"),
        pk=item_id,
    )
    now = datetime.now(UTC)
    item.elapsed = _mins(now - item.created_at) if item.created_at else 0
    item.preparing = _mins(now - item.started_at) if item.started_at else None
    item.table_code = item.order.table.code if item.order.table else ""
    html = render_to_string(
        "pos/kitchen/_kitchen_card.html",
        {
            "item": item,
            "is_admin": True,
        },
        request=request,
    )
    return HttpResponse(html)


@role_required("waiter", "kitchen", "admin")
@require_POST
def pos_update_item_status(request, order_id, item_id):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        data = request.POST
    status = data.get("status")
    reason = data.get("reason", "")
    if not status:
        return JsonResponse({"error": "status is required"}, status=400)
    try:
        OrderService.set_item_status(
            order_id,
            item_id,
            status,
            actor=_actor_role(request),
            reason=reason,
        )
    except ValueError as exc:
        return HttpResponse(str(exc), status=400)
    item = get_object_or_404(
        OrderItem.objects.select_related("order__table"),
        pk=item_id,
        order_id=order_id,
    )
    now = datetime.now(UTC)
    item.elapsed = _mins(now - item.created_at) if item.created_at else 0
    item.preparing = _mins(now - item.started_at) if item.started_at else None
    item.table_code = item.order.table.code if item.order.table else ""
    html = render_to_string(
        "pos/kitchen/_kitchen_card.html",
        {
            "item": item,
            "is_admin": (
                request.user.is_superuser
                or (request.user.role and request.user.role.name == "admin")
            ),
        },
        request=request,
    )
    return HttpResponse(html)


@role_required("waiter", "admin")
def pos_product_options(request, product_id):
    """Devuelve la configuración de opciones de un producto para el modal POS."""
    product = get_object_or_404(
        Product.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        ),
        pk=product_id,
    )
    return JsonResponse(MenuOptionService.pos_option_config(product))


@role_required("admin")
def audit_logs(request):
    from gourmet.apps.accounts.models import AuditLog

    qs = AuditLog.objects.select_related("user")
    tenant = _tenant(request)
    if tenant:
        qs = qs.filter(tenant=tenant)
    logs = qs.all()[:200]
    return render(request, "pos/reports/audit_logs.html", {"logs": logs})


MAX_CART_QTY = 99


def cart_key(table_code: str) -> str:
    return f"cart{table_code}"


def _line_id(product_id: UUID, option_value_ids: list[str]) -> str:
    normalized = sorted(str(value_id) for value_id in option_value_ids)
    raw = f"{product_id}:{':'.join(normalized)}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _options_label(selected_options: list[dict]) -> str:
    if not selected_options:
        return ""

    return "; ".join(
        f"{option.get('group_name')}: {option.get('value_name')}"
        for option in selected_options
    )


STATUS_LABELS: dict[str, str] = {
    OrderItem.Status.PENDING: "Recibido",
    OrderItem.Status.PREPARING: "En preparación",
    OrderItem.Status.READY: "Listo para entregar",
    OrderItem.Status.SERVED: "Entregado",
}


def _qr_session_key(table_code: str) -> str:
    return "qr_orders"


def _session_bill(request: HttpRequest, table_code: str) -> dict[str, Any]:
    """Suma de las cuentas QR de esta sesión EN ESTA MESA."""
    ids = request.session.get(_qr_session_key(table_code), [])
    oq = Order.objects.filter(
        pk__in=ids,
        source=Order.Source.QR,
        table__code=table_code,
        status=Order.Status.OPEN,
    )
    tenant = _tenant(request)
    if tenant:
        oq = oq.filter(tenant=tenant)
    orders = oq.prefetch_related("payments").order_by("created_at")
    total = Decimal("0.00")
    paid = Decimal("0.00")
    count = 0
    for order in orders:
        count += 1
        total += order.total
        paid += sum((p.amount for p in order.payments.all()), Decimal("0.00"))
    return {
        "bill_count": count,
        "bill_total": total,
        "bill_paid": paid,
        "bill_remaining": max(total - paid, Decimal("0.00")),
    }


def _register_qr_order(request: HttpRequest, table_code: str, order_id: UUID) -> None:
    key = _qr_session_key(table_code)
    ids = request.session.get(key, [])
    if str(order_id) not in ids:
        ids.append(str(order_id))
    request.session[key] = ids
    request.session.modified = True


def _get_qr_order(request: HttpRequest, table_code: str, order_id: UUID) -> Order:
    order = get_object_or_404(
        Order.objects.filter(
            **({"tenant": _tenant(request)} if _tenant(request) else {})
        )
        .select_related("table")
        .prefetch_related("items", "payments"),
        pk=order_id,
        source=Order.Source.QR,
    )
    if order.table is None or order.table.code != table_code:
        raise Http404
    return order


def _overall_label(order: Order) -> str:
    progress = OrderService.order_progress(order)
    if progress <= 0:
        return "Recibido"
    if progress == 1:
        return "En preparación"
    if progress == 2:
        return "Listo para entregar"
    return "Entregado"


def _order_status_context(
    request: HttpRequest,
    table_code: str,
    order: Order,
    error: str = "",
) -> dict[str, Any]:
    items: list[Any] = list(
        order.items.exclude(status=OrderItem.Status.CANCELLED).order_by("created_at")
    )
    for item in items:
        item.status_label = STATUS_LABELS.get(item.status, item.status)
        item.can_modify = item.status == OrderItem.Status.PENDING
        item.can_cancel = item.status == OrderItem.Status.PENDING
    return {
        "order": order,
        "table_code": table_code,
        "items": items,
        "cancelled_count": order.items.filter(
            status=OrderItem.Status.CANCELLED
        ).count(),
        "can_add": OrderService.can_customer_add(order),
        "paid": OrderService.is_order_paid(order),
        "overall_label": _overall_label(order),
        "error": error,
        **_session_bill(request, table_code),
    }


def _render_order_status(
    request: HttpRequest,
    table_code: str,
    order: Order,
    full_page: bool = False,
    error: str = "",
) -> HttpResponse:
    ctx = _order_status_context(request, table_code, order, error)
    if request.headers.get("HX-Request") or not full_page:
        return HttpResponse(
            render_to_string("pos/_order_status_box.html", ctx, request=request)
        )
    return render(request, "pos/customer_order_status.html", ctx)


def _actor_role(request: HttpRequest) -> str:
    if request.user.is_superuser:
        return "admin"
    role = getattr(request.user, "role", None)
    return role.name if role else "waiter"


def _is_staff_manager(request: HttpRequest) -> bool:
    user = request.user
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    role = getattr(user, "role", None)
    return role is not None and role.name in ("waiter", "admin")


def _manage_context(request: HttpRequest) -> dict[str, Any]:
    to_serve: list[Any] = list(OrderService.list_to_serve(tenant=_tenant(request)))
    editable: list[Any] = list(
        OrderItem.objects.filter(
            status=OrderItem.Status.PENDING,
            order__status=Order.Status.OPEN,
            product__requires_preparation=True,
            **({"order__tenant": _tenant(request)} if _tenant(request) else {}),
        )
        .select_related("order", "order__table", "product")
        .order_by("order__table__code", "created_at")
    )
    for item in to_serve + editable:
        item.table_code = item.order.table.code if item.order.table else "Sin mesa"
    return {"to_serve": to_serve, "editable": editable}


def _render_manage_sections(request: HttpRequest) -> HttpResponse:
    return HttpResponse(
        render_to_string(
            "pos/_to_serve_sections.html",
            _manage_context(request),
            request=request,
        )
    )


def _get_cart_lines(request: HttpRequest, table_code: str) -> list[dict]:
    data = request.session.get(cart_key(table_code), {})

    if isinstance(data, dict) and "lines" in data:
        return data.get("lines", [])

    lines: list[dict] = []

    # Compatibilidad con carrito viejo: {product_id: quantity}
    if isinstance(data, dict):
        for product_id, quantity in data.items():
            try:
                parsed_product_id = UUID(str(product_id))
            except (TypeError, ValueError, AttributeError):
                continue

            try:
                parsed_quantity = int(quantity)
            except (TypeError, ValueError):
                continue

            if parsed_quantity <= 0:
                continue

            lines.append(
                {
                    "line_id": _line_id(parsed_product_id, []),
                    "product_id": str(parsed_product_id),
                    "quantity": min(parsed_quantity, MAX_CART_QTY),
                    "option_value_ids": [],
                    "unit_price": None,
                    "selected_options": [],
                }
            )

    return lines


def _save_cart_lines(
    request: HttpRequest,
    table_code: str,
    lines: list[dict],
) -> None:
    request.session[cart_key(table_code)] = {"lines": lines}
    request.session.modified = True


def _cart_branch(request: HttpRequest, key: str) -> Any:
    """Branch a public cart orders from: the table's, or the link's chosen one.

    ``key`` is a table code, or ``@<slug>`` for the social-media order link.
    """
    from gourmet.apps.accounts.models import Branch

    tenant = _tenant(request) or getattr(request, "tenant", None)
    if key.startswith("@"):
        if tenant is None:
            return None
        branches = Branch.objects.filter(tenant=tenant, is_active=True)
        chosen = request.session.get(f"link_branch:{key[1:]}")
        if chosen:
            return branches.filter(slug=chosen).first()
        return branches.first() if branches.count() == 1 else None
    tables = Table._base_manager.filter(code=key).select_related("branch")
    if tenant is not None:
        tables = tables.filter(tenant=tenant)
    table = tables.first()
    return table.branch if table is not None else None


def _cart_context(request: HttpRequest, table_code: str) -> dict[str, Any]:
    lines = _get_cart_lines(request, table_code)
    now = django_tz.localtime()
    branch = _cart_branch(request, table_code)

    cart_lines: list[dict[str, Any]] = []
    cart_total = Decimal("0.00")
    cart_count = 0
    has_invalid = False

    for line in lines:
        try:
            raw_product_id = line.get("product_id")
            product_id = UUID(str(raw_product_id)) if raw_product_id else None

            if product_id is None:
                continue

            product = (
                Product.objects.select_related("category").filter(pk=product_id).first()
            )
            quantity = min(int(line.get("quantity", 1)), MAX_CART_QTY)
        except (TypeError, ValueError, AttributeError):
            continue

        option_value_ids = line.get("option_value_ids", [])
        stored_unit_price = Decimal(str(line.get("unit_price") or "0.00"))
        selected_options = line.get("selected_options", [])
        valid = True
        unit_price = stored_unit_price

        if product is None:
            valid = False
        else:
            if not MenuAvailabilityService.is_product_orderable(
                product, now
            ) or not branch_menu.sold_in(product, branch):
                valid = False

            try:
                selected_options, price_delta = MenuOptionService.validate_selection(
                    product,
                    option_value_ids,
                )
                base = branch_menu.price_for(product, branch)
                computed_price = (base + price_delta).quantize(Decimal("0.01"))

                if valid:
                    unit_price = computed_price
            except ValueError:
                valid = False

        if not valid:
            has_invalid = True

        line_total = unit_price * quantity
        cart_total += line_total
        cart_count += quantity

        cart_lines.append(
            {
                "line_id": line.get("line_id"),
                "product_id": line.get("product_id"),
                "product_name": product.name if product else "Producto no disponible",
                "quantity": quantity,
                "unit_price": unit_price,
                "total": line_total,
                "options": selected_options,
                "options_label": _options_label(selected_options),
                "invalid": not valid,
            }
        )

    return {
        "cart_lines": cart_lines,
        "cart_items": cart_lines,
        "cart_total": cart_total,
        "cart_count": cart_count,
        "has_invalid": has_invalid,
        "table_code": table_code,
    }


def _render_cart(request: HttpRequest, table_code: str) -> HttpResponse:
    return HttpResponse(
        render_to_string(
            "pos/customer/_cart_summary.html",
            _cart_context(request, table_code),
            request=request,
        )
    )


def menu_public(request: HttpRequest, table_code: str) -> HttpResponse:
    """Vista pública del menú para autogestión por QR."""
    OrderService.auto_close_due_tables()
    tq = Table.objects.filter(code=table_code, is_active=True)
    if _tenant(request):
        tq = tq.filter(tenant=_tenant(request))
    tenant = _tenant(request)
    if tenant:
        tq = tq.filter(tenant=tenant)
    table = get_object_or_404(tq)
    now = django_tz.localtime()

    cq = Category.objects.filter(is_active=True)
    tenant = _tenant(request)
    if tenant:
        cq = cq.filter(tenant=tenant)
    categories = cq.prefetch_related("availability_rules").order_by(
        "sort_order", "name"
    )

    available_categories = [
        category
        for category in categories
        if MenuAvailabilityService.is_category_available(category, now)
    ]

    pq = Product.objects.filter(category__in=available_categories)
    tenant = _tenant(request)
    if tenant:
        pq = pq.filter(tenant=tenant)
    products = branch_menu.for_branch(
        pq.select_related("category")
        .prefetch_related("tags")
        .order_by("category__sort_order", "sort_order", "name"),
        table.branch,
    )

    return render(
        request,
        "pos/customer/customer_menu.html",
        {
            "table": table,
            "products": products,
            "categories": available_categories,
            **_cart_context(request, table_code),
        },
    )


def option_groups(attachments: Any) -> tuple[list[dict], list[dict]]:
    """Option groups and conditional rules for the product modal's JS."""
    groups = []
    conditions = []
    for attachment in attachments:
        group = attachment.option_group
        min_selections = group.min_selections
        if attachment.is_required and min_selections < 1:
            min_selections = 1
        groups.append(
            {
                "id": str(group.pk),
                "name": group.name,
                "required": attachment.is_required or min_selections > 0,
                "min": min_selections,
                "max": group.max_selections,
                "multiple": group.selection_type == "multiple",
            }
        )
        if attachment.condition_parent is not None:
            conditions.append(
                {
                    "group": str(group.pk),
                    "parent": str(attachment.condition_parent.option_group_id),
                    "values": [
                        str(condition_value.pk)
                        for condition_value in attachment.condition_values.all()
                    ],
                }
            )
    return groups, conditions


def product_modal_public(
    request: HttpRequest,
    table_code: str,
    product_id: UUID,
) -> HttpResponse:
    table = get_object_or_404(
        Table.objects.filter(
            code=table_code,
            is_active=True,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
    )
    pq = Product.objects.select_related("category").prefetch_related("tags")
    if _tenant(request):
        pq = pq.filter(tenant=_tenant(request))
    product = get_object_or_404(pq, pk=product_id)
    product.branch_price = branch_menu.price_for(  # type: ignore[attr-defined]
        product, table.branch
    )
    now = django_tz.localtime()
    orderable = MenuAvailabilityService.is_product_orderable(
        product, now
    ) and branch_menu.sold_in(product, table.branch)
    attachments = MenuOptionService.get_product_attachments(product)

    edit_item: OrderItem | None = None
    staff = _is_staff_manager(request)
    raw_edit = request.GET.get("edit_item", "")
    if raw_edit:
        candidate: OrderItem | None = None
        try:
            candidate = OrderItem.objects.get(
                pk=UUID(raw_edit),
                product=product,
                status=OrderItem.Status.PENDING,
                order__status=Order.Status.OPEN,
                order__table__code=table_code,
            )
        except (ValueError, OrderItem.DoesNotExist):
            candidate = None
        if candidate is not None:
            in_session = str(candidate.order_id) in request.session.get(
                _qr_session_key(table_code), []
            )
            if staff or (candidate.order.source == Order.Source.QR and in_session):
                edit_item = candidate
    if edit_item is not None:
        orderable = True

    groups, conditions = option_groups(attachments)

    if edit_item is not None:
        if staff:
            submit_url = reverse(
                "pos_modify_item",
                kwargs={
                    "order_id": edit_item.order_id,
                    "item_id": edit_item.pk,
                },
            )
        else:
            submit_url = reverse(
                "customer_modify_item",
                kwargs={
                    "table_code": table_code,
                    "order_id": edit_item.order_id,
                    "item_id": edit_item.pk,
                },
            )
        item_id = str(edit_item.pk)
        preselected = [
            UUID(option["value_id"])
            for option in (edit_item.selected_options or [])
            if option.get("value_id")
        ]
        edit_quantity = edit_item.quantity
    else:
        submit_url = reverse("add_to_cart", kwargs={"table_code": table_code})
        item_id = ""
        preselected = []
        edit_quantity = 1

    modal_config = {
        "product_id": str(product.pk),
        "submit_url": submit_url,
        "item_id": item_id,
        "base_price": str(product.shown_price),
        "orderable": orderable,
        "groups": groups,
        "conditions": conditions,
    }

    return render(
        request,
        "pos/_product_modal.html",
        {
            "table_code": table_code,
            "product": product,
            "attachments": attachments,
            "orderable": orderable,
            "modal_config": modal_config,
            "edit_item": edit_item,
            "preselected": preselected,
            "edit_quantity": edit_quantity,
        },
    )


def cart_add_line(
    request: HttpRequest,
    table_code: str,
    product: Product,
    quantity: int,
    option_values: list[str],
) -> bool:
    """Validate a product + options and merge it into the session cart."""
    branch = _cart_branch(request, table_code)
    if not MenuAvailabilityService.is_product_orderable(
        product
    ) or not branch_menu.sold_in(product, branch):
        return False

    try:
        selected_options, price_delta = MenuOptionService.validate_selection(
            product,
            option_values,
        )
    except ValueError:
        return False

    base = branch_menu.price_for(product, branch)
    unit_price = (base + price_delta).quantize(Decimal("0.01"))
    selected_ids = [str(option["value_id"]) for option in selected_options]
    line_key = _line_id(product.pk, selected_ids)

    lines = _get_cart_lines(request, table_code)
    existing_line = next(
        (line for line in lines if line.get("line_id") == line_key),
        None,
    )

    if existing_line:
        existing_line["quantity"] = min(
            existing_line.get("quantity", 0) + quantity,
            MAX_CART_QTY,
        )
        existing_line["unit_price"] = str(unit_price)
        existing_line["selected_options"] = selected_options
    else:
        lines.append(
            {
                "line_id": line_key,
                "product_id": str(product.pk),
                "quantity": quantity,
                "option_value_ids": selected_ids,
                "unit_price": str(unit_price),
                "selected_options": selected_options,
            }
        )

    _save_cart_lines(request, table_code, lines)
    return True


@require_POST
def add_to_cart(request: HttpRequest, table_code: str) -> HttpResponse:
    """Agrega producto al carrito (sesión) vía HTMX/fetch."""
    get_object_or_404(
        Table.objects.filter(
            code=table_code,
            is_active=True,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
    )

    raw_product_id = request.POST.get("product_id", "")
    raw_quantity = request.POST.get("quantity", "1")
    option_values = request.POST.getlist("option_values")

    try:
        product_id = UUID(str(raw_product_id))
        quantity = int(raw_quantity)
    except (TypeError, ValueError, AttributeError):
        return HttpResponse(status=400)

    if not 1 <= quantity <= MAX_CART_QTY:
        return HttpResponse(status=400)

    product = Product.objects.select_related("category").filter(pk=product_id).first()

    if product is None:
        return HttpResponse(status=400)

    if not cart_add_line(request, table_code, product, quantity, option_values):
        return HttpResponse(status=400)
    return _render_cart(request, table_code)


@require_POST
def remove_from_cart(request: HttpRequest, table_code: str) -> HttpResponse:
    """Elimina una línea del carrito (sesión) vía HTMX."""
    get_object_or_404(
        Table.objects.filter(
            code=table_code,
            is_active=True,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
    )

    line_id = request.POST.get("line_id", "")
    lines = _get_cart_lines(request, table_code)

    if line_id:
        lines = [line for line in lines if line.get("line_id") != line_id]
    else:
        # Compatibilidad con eliminación vieja por product_id
        try:
            product_key = str(UUID(str(request.POST.get("product_id", ""))))
        except (TypeError, ValueError, AttributeError):
            return HttpResponse(status=400)

        lines = [line for line in lines if line.get("product_id") != product_key]

    _save_cart_lines(request, table_code, lines)
    return _render_cart(request, table_code)


@require_POST
def checkout_qr(request: HttpRequest, table_code: str) -> HttpResponse:
    """Confirma el pedido y lo envía a cocina."""
    tq = Table.objects.filter(code=table_code, is_active=True)
    if _tenant(request):
        tq = tq.filter(tenant=_tenant(request))
    tenant = _tenant(request)
    if tenant:
        tq = tq.filter(tenant=tenant)
    table = get_object_or_404(tq)
    lines = _get_cart_lines(request, table_code)

    if not lines:
        messages.error(request, "El carrito está vacío")
        return redirect("menu_public", table_code=table_code)

    product_ids = [
        UUID(str(line.get("product_id"))) for line in lines if line.get("product_id")
    ]
    has_prep = Product.objects.filter(
        pk__in=product_ids, requires_preparation=True
    ).exists()

    force_new = bool(request.session.pop(f"qr_new_order_{table_code}", False))
    existing_order = (
        Order.objects.filter(
            table=table,
            status=Order.Status.OPEN,
            source=Order.Source.QR,
        )
        .prefetch_related("items")
        .first()
    )
    if (
        existing_order is not None
        and not force_new
        and has_prep
        and not OrderService.can_customer_add(existing_order)
    ):
        messages.error(
            request,
            "Tu pedido ya está listo o entregado. Pide ayuda al mesero "
            "o crea un nuevo pedido desde el estado de tu orden.",
        )
        return redirect(
            "customer_order_status",
            table_code=table_code,
            order_id=existing_order.pk,
        )

    recent_qr = Order.objects.filter(
        table=table,
        source=Order.Source.QR,
        created_at__gte=django_tz.now() - timedelta(minutes=QR_WINDOW_MINUTES),
    ).count()
    if recent_qr >= QR_MAX_ORDERS_PER_WINDOW:
        messages.error(
            request,
            "Se hicieron muchos pedidos desde esta mesa en pocos minutos. "
            "Pide ayuda al mesero, por favor.",
        )
        return redirect("menu_public", table_code=table_code)

    try:
        order = OrderService.create_from_cart_lines(
            table.pk,
            lines,
            notes="Pedido desde QR (autogestión)",
            source=Order.Source.QR,
            force_new=force_new or existing_order is None,
        )
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("menu_public", table_code=table_code)
    except Exception as exc:
        messages.error(request, f"Error al crear el pedido: {exc}")
        return redirect("menu_public", table_code=table_code)

    request.session.pop(cart_key(table_code), None)
    _register_qr_order(request, table_code, order.pk)
    request.session.modified = True
    messages.success(request, "¡Pedido enviado a cocina!")
    return render(
        request,
        "pos/customer/order_success.html",
        {"order": order, "table": table},
    )


def customer_orders(request: HttpRequest, table_code: str) -> HttpResponse:
    get_object_or_404(
        Table.objects.filter(
            code=table_code,
            is_active=True,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
    )
    ids = request.session.get(_qr_session_key(table_code), [])
    orders: list[Any] = list(
        Order.objects.filter(
            pk__in=ids,
            source=Order.Source.QR,
            table__code=table_code,
        )
        .select_related("table")
        .prefetch_related("items", "payments")
        .order_by("-created_at")
    )
    for order in orders:
        order.overall_label_ = _overall_label(order)
        order.paid_ = OrderService.is_order_paid(order)
        order.paid_amount_ = sum(
            (p.amount for p in order.payments.all()), Decimal("0.00")
        )
        order.remaining_ = max(order.total - order.paid_amount_, Decimal("0.00"))
        order.is_open_ = order.status == Order.Status.OPEN
    return render(
        request,
        "pos/customer_orders.html",
        {
            "table_code": table_code,
            "orders": orders,
            **_session_bill(request, table_code),
        },
    )


def customer_order_status(
    request: HttpRequest, table_code: str, order_id: UUID
) -> HttpResponse:
    """Detalle público del pedido con estado en vivo."""
    order = _get_qr_order(request, table_code, order_id)
    if order.table:
        table_code = order.table.code
    return _render_order_status(request, table_code, order, full_page=True)


@require_POST
def customer_cancel_item(
    request: HttpRequest,
    table_code: str,
    order_id: UUID,
    item_id: UUID,
) -> HttpResponse:
    order = _get_qr_order(request, table_code, order_id)
    if str(order.pk) not in request.session.get(_qr_session_key(table_code), []):
        raise Http404
    item = get_object_or_404(OrderItem, pk=item_id, order=order)
    error = ""
    if item.status != OrderItem.Status.PENDING:
        error = "Este item ya está en preparación; pide ayuda al mesero."
    else:
        OrderService.remove_item(order.pk, item.pk)
        OrderService.checkout(order.pk)
    order = OrderService.get(order.pk)
    return _render_order_status(request, table_code, order, error=error)


@require_POST
def customer_modify_item(
    request: HttpRequest,
    table_code: str,
    order_id: UUID,
    item_id: UUID,
) -> HttpResponse:
    order = _get_qr_order(request, table_code, order_id)
    if str(order.pk) not in request.session.get(_qr_session_key(table_code), []):
        raise Http404
    error = ""
    try:
        quantity = int(request.POST.get("quantity", "1"))
        if not 1 <= quantity <= MAX_CART_QTY:
            raise ValueError("Cantidad inválida")
        OrderService.modify_item(
            order.pk,
            item_id,
            quantity,
            request.POST.getlist("option_values"),
        )
    except (TypeError, ValueError) as exc:
        error = str(exc)
    order = OrderService.get(order.pk)
    return _render_order_status(request, table_code, order, error=error)


@require_POST
def customer_new_order(request: HttpRequest, table_code: str) -> HttpResponse:
    """Marca que el próximo checkout debe crear una orden nueva."""
    get_object_or_404(
        Table.objects.filter(
            code=table_code,
            is_active=True,
            **({"tenant": _tenant(request)} if _tenant(request) else {}),
        )
    )
    request.session[f"qr_new_order_{table_code}"] = True
    request.session.modified = True
    messages.info(
        request,
        "Nuevo pedido iniciado: agrega items y confirma para enviarlo "
        "como una orden separada.",
    )
    return redirect("menu_public", table_code=table_code)


@role_required("waiter", "admin")
def pos_to_serve(request: HttpRequest) -> HttpResponse:
    """Panel de mesero: entregar, editar y cancelar."""
    OrderService.auto_close_due_tables()
    ctx = _manage_context(request)
    ctx["tables"] = Table.objects.filter(
        is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
    ).order_by("code")
    ctx["waste_reasons"] = waste_reason_names(_tenant(request))
    return render(request, "pos/to_serve.html", ctx)


def waste_reason_names(tenant: Any) -> list[str]:
    """The restaurant's waste reasons, or sensible defaults until it has some."""
    from gourmet.apps.inventory.models import DEFAULT_WASTE_REASONS, WasteReason

    names = list(
        WasteReason.objects.filter(tenant=tenant).values_list("name", flat=True)
    )
    return names or list(DEFAULT_WASTE_REASONS)


@role_required("waiter", "admin")
@require_POST
def pos_serve_item(request, order_id, item_id):
    try:
        OrderService.set_item_status(
            order_id,
            item_id,
            OrderItem.Status.SERVED,
            actor=_actor_role(request),
        )
        log_audit(request, "item.served", str(item_id)[:8])
    except ValueError as exc:
        return HttpResponse(str(exc), status=400)
    return _render_manage_sections(request)


@role_required("waiter", "admin")
def pos_serve_list(request):
    """Items listos para entregar + no-prep pendientes, en JSON para el POS."""
    items = []
    for item in OrderService.list_to_serve(tenant=_tenant(request)):
        items.append(
            {
                "id": str(item.pk),
                "order_id": str(item.order_id),
                "table_code": (
                    item.order.table.code if item.order.table else "Sin mesa"
                ),
                "product_name": item.product_name,
                "quantity": item.quantity,
                "status": item.status,
                "options_label": "; ".join(
                    f"{o.get('group_name')}: {o.get('value_name')}"
                    for o in (item.selected_options or [])
                ),
            }
        )
    return JsonResponse({"items": items})


@role_required("waiter", "admin")
@require_POST
def pos_cancel_ready(request, order_id, item_id):
    reason = request.POST.get("reason", "").strip()
    try:
        OrderService.set_item_status(
            order_id,
            item_id,
            OrderItem.Status.CANCELLED,
            actor=_actor_role(request),
            reason=reason,
        )
        log_audit(
            request,
            "item.cancelled_ready",
            str(item_id)[:8],
            f"motivo={reason}",
        )
    except ValueError as exc:
        return HttpResponse(str(exc), status=400)
    return _render_manage_sections(request)


@role_required("waiter", "admin")
@require_POST
def pos_modify_item(request, order_id, item_id):
    try:
        quantity = int(request.POST.get("quantity", "1"))
        if not 1 <= quantity <= MAX_CART_QTY:
            raise ValueError("Cantidad inválida")
        OrderService.modify_item(
            order_id,
            item_id,
            quantity,
            request.POST.getlist("option_values"),
        )
        log_audit(request, "item.modified", str(item_id)[:8])
    except (TypeError, ValueError) as exc:
        return HttpResponse(str(exc), status=400)
    return _render_manage_sections(request)


@role_required("waiter", "admin")
def pos_table_bill(request, table_id):
    table = get_object_or_404(Table, pk=table_id)
    bill = OrderService.table_bill(table_id, tenant=_tenant(request))
    orders = []
    for row in bill["orders"]:
        order = row["order"]
        items = [i for i in order.items.all() if i.status != OrderItem.Status.CANCELLED]
        orders.append(
            {
                "id": str(order.pk),
                "short": str(order.pk)[:8],
                "source": order.source,
                "customer_name": order.customer_name,
                "created_at": order.created_at.strftime("%H:%M"),
                "total": str(order.total),
                "paid": str(row["paid"]),
                "remaining": str(row["remaining"]),
                "can_close": all(i.status == OrderItem.Status.SERVED for i in items),
                "items": [
                    {
                        "id": str(i.pk),
                        "name": i.product_name,
                        "price": str(i.product_price),
                        "quantity": i.quantity,
                        "status": i.status,
                        "options_label": "; ".join(
                            f"{op.get('group_name')}: {op.get('value_name')}"
                            for op in (i.selected_options or [])
                        ),
                    }
                    for i in items
                ],
            }
        )
    return JsonResponse(
        {
            "table_id": str(table.id),
            "table_code": table.code,
            "orders": orders,
            "total": str(bill["total"]),
            "paid": str(bill["paid"]),
            "remaining": str(bill["remaining"]),
        }
    )


@role_required("admin", "waiter")
def generate_qr_table(request: HttpRequest, table_code: str) -> HttpResponse:
    """Genera QR para una mesa específica."""
    img = qrcode.make(_qr_menu_url(request, table_code))
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return HttpResponse(buffer.getvalue(), content_type="image/png")


def _qr_menu_url(request: HttpRequest, table_code: str) -> str:
    return request.build_absolute_uri(
        reverse("menu_public", kwargs={"table_code": table_code})
    )


@role_required("admin", "waiter")
def print_qr_tables(request: HttpRequest) -> HttpResponse:
    """Vista para imprimir todos los QRs de las mesas."""
    tables = Table.objects.filter(
        is_active=True, **({"tenant": _tenant(request)} if _tenant(request) else {})
    ).order_by("code")
    tables_with_qr = [
        {"table": table, "url": _qr_menu_url(request, table.code)} for table in tables
    ]
    return render(
        request,
        "pos/print/print_qr_tables.html",
        {
            "tables": tables_with_qr,
            "business_name": getattr(_tenant(request), "business_name", "")
            or settings.BUSINESS_NAME,
        },
    )
