from collections import defaultdict
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.models import Branch
from gourmet.apps.accounts.tenancy import current_tenant

from . import stock as levels
from .models import BranchStock, InventoryItem, InventoryMovement
from .services import InventoryService


@role_required("admin", module="inventory")
def inventory_list(request):
    tenant = current_tenant(request)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create":
            name = request.POST["name"].strip()
            if name:
                unit = request.POST.get("unit", "unit")
                stock = Decimal(request.POST.get("stock", "0"))
                min_stock = Decimal(request.POST.get("min_stock", "0"))
                cost = request.POST.get("cost_price") or None
                InventoryService.create_item(
                    name,
                    unit,
                    stock,
                    min_stock,
                    Decimal(cost) if cost else None,
                    tenant=tenant,
                )
                log_audit(request, "inventory.create", name)
                messages.success(request, f"Insumo '{name}' creado")
        elif action == "edit":
            item = (
                get_object_or_404(
                    InventoryItem, pk=request.POST["item_id"], tenant=tenant
                )
                if tenant
                else get_object_or_404(InventoryItem, pk=request.POST["item_id"])
            )
            item.name = request.POST["name"].strip()
            item.unit = request.POST.get("unit", "unit")
            cp = request.POST.get("cost_price")
            item.set_cost_price(Decimal(cp) if cp else None)
            item.save()
            levels.set_levels(
                item,
                levels.branch_for(tenant),
                min_stock=Decimal(request.POST.get("min_stock", "0")),
            )
            messages.success(request, f"Insumo '{item.name}' actualizado")
        return HttpResponseRedirect(request.path)

    tenant = current_tenant(request)
    items = levels.with_stock(
        (
            InventoryItem.objects.filter(tenant=tenant)
            if tenant
            else InventoryItem.objects.all()
        ).order_by("name"),
        levels.branch_for(tenant),
    )
    low_stock = InventoryService.low_stock_items(tenant=tenant)
    total_value = sum((i.stock * i.cost_price) for i in items if i.cost_price)
    cost_rises = [
        {
            "item": i,
            "pct": i.cost_increase_pct,
            "dishes": sorted({r.product.name for r in i.recipes.all()}),
        }
        for i in items.prefetch_related("recipes__product")
        if i.cost_increase_pct
    ]
    stock_branch = levels.branch_for(tenant)
    return render(
        request,
        "pos/inventory/inventory.html",
        {
            "items": items,
            "low_stock": low_stock,
            "total_value": total_value,
            "cost_rises": cost_rises,
            "stock_branch": stock_branch,
            "by_branch": _stock_by_branch(items, stock_branch),
        },
    )


def _stock_by_branch(items, stock_branch) -> dict[str, Any]:
    """Every branch's stock of each item, to see where to move goods from."""
    if stock_branch is None:
        return {}
    branches = list(
        Branch.objects.filter(tenant_id=stock_branch.tenant_id, is_active=True)
    )
    if len(branches) < 2:
        return {}
    have = {
        (row.item_id, row.branch_id): row.stock
        for row in BranchStock.objects.filter(item__in=items, branch__in=branches)
    }
    return {
        "branches": branches,
        "rows": [
            (item, [have.get((item.pk, b.pk), Decimal("0")) for b in branches])
            for item in items
        ],
    }


@role_required("admin", module="inventory")
@require_POST
def inventory_adjust(request, item_id):
    tenant = current_tenant(request)
    item = (
        get_object_or_404(InventoryItem, pk=item_id, tenant=tenant)
        if tenant
        else get_object_or_404(InventoryItem, pk=item_id)
    )
    qty = Decimal(request.POST["quantity"])
    ref = request.POST.get("reference", "")
    branch = levels.branch_for(tenant)
    if qty > 0:
        levels.add(item, qty, branch, ref or "manual:in")
        log_audit(request, "inventory.adjust", item.name, f"+{qty} {item.unit}")
        messages.success(request, f"+{qty} {item.unit} a '{item.name}'")
    elif qty < 0:
        removed = levels.take(item, -qty, branch, ref or "manual:out", partial=True)
        log_audit(request, "inventory.adjust", item.name, f"-{removed} {item.unit}")
        messages.success(request, f"{removed} {item.unit} de '{item.name}'")
    else:
        messages.warning(request, "Cantidad debe ser diferente de 0")
    return HttpResponseRedirect(request.META.get("HTTP_REFERER", "/pos/inventory/"))


@role_required("admin", module="inventory")
@require_POST
def inventory_delete(request, item_id):
    tenant = current_tenant(request)
    item = (
        get_object_or_404(InventoryItem, pk=item_id, tenant=tenant)
        if tenant
        else get_object_or_404(InventoryItem, pk=item_id)
    )
    name = item.name
    item.delete()
    log_audit(request, "inventory.delete", name)
    messages.success(request, f"Insumo '{name}' eliminado")
    return HttpResponseRedirect("/pos/inventory/")


@role_required("admin", module="inventory")
def movement_list(request):
    item_id = request.GET.get("item_id") or None
    tenant = current_tenant(request)
    movements = InventoryService.list_movements(item_id=item_id, tenant=tenant)
    return render(
        request,
        "pos/inventory/movements.html",
        {"movements": movements},
    )


@role_required("admin", module="inventory")
def recipe_list(request):
    """Recipes plus the real cost per dish (ingredients + kitchen labor)."""
    from gourmet.apps.menu.models import Product

    from .costing import dish_costs, labor_rate

    tenant = current_tenant(request)
    products = Product.objects.select_related("category").order_by(
        "category__sort_order", "name"
    )
    if tenant is not None:
        products = products.filter(tenant=tenant)
    if request.method == "POST":
        product = get_object_or_404(products, pk=request.POST.get("product"))
        raw = request.POST.get("prep_minutes", "")
        if raw.isdigit() and int(raw) <= 600:
            product.prep_minutes = int(raw)
            product.save(update_fields=["prep_minutes"])
            log_audit(request, "product.prep_minutes", product.name, raw)
            messages.success(request, f"{product.name}: {raw} min de preparación")
        else:
            messages.error(request, "Minutos inválidos (0 a 600)")
        return HttpResponseRedirect(request.path)
    product_list = list(products)
    costs = dish_costs(product_list, tenant)
    rows = []
    for p in product_list:
        dish = costs.get(p.pk)
        margin = None
        if dish and dish.total is not None and p.price:
            margin = ((p.price - dish.total) / p.price * 100).quantize(Decimal("0.1"))
        rows.append({"product": p, "cost": dish, "margin": margin})
    return render(
        request,
        "pos/inventory/recipes.html",
        {
            "recipes": InventoryService.list_recipes(tenant=tenant),
            "rows": rows,
            "labor_rate": labor_rate(tenant),
        },
    )


@role_required("admin", module="inventory")
def used_today(request):
    today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    tenant = current_tenant(request)
    mv = InventoryMovement.objects.filter(
        created_at__gte=today_start,
        type=InventoryMovement.Type.OUT,
    )
    if tenant:
        mv = mv.filter(item__tenant=tenant)
    movements = mv.select_related("item").order_by("item__name", "-created_at")

    summary = defaultdict(lambda: Decimal("0.000"))
    total_cost = Decimal("0")
    for m in movements:
        summary[m.item.name] += m.quantity
        if m.item.cost_price:
            total_cost += m.quantity * m.item.cost_price

    return render(
        request,
        "pos/inventory/used_today.html",
        {
            "movements": movements,
            "summary": dict(sorted(summary.items())),
            "total_cost": total_cost,
        },
    )


@role_required("admin", module="inventory")
@require_POST
def inventory_transfer(request):
    tenant = current_tenant(request)
    source = levels.branch_for(tenant)
    try:
        item = InventoryItem.objects.filter(
            pk=UUID(request.POST.get("item", "")), tenant=tenant
        ).first()
        target = Branch.objects.filter(
            pk=UUID(request.POST.get("to", "")), tenant=tenant, is_active=True
        ).first()
        qty = Decimal(request.POST.get("quantity", "0"))
        if item is None or target is None or tenant is None:
            raise ValueError("Elige insumo y sucursal de destino")
        levels.transfer(item, qty, source, target)
    except (ValueError, ArithmeticError) as exc:
        messages.error(request, str(exc) or "Cantidad inválida")
    else:
        log_audit(
            request,
            "inventory.transfer",
            item.name,
            f"{qty} {item.unit} {source.name} -> {target.name}",
        )
        messages.success(
            request, f"{qty:g} {item.unit} de {item.name} enviados a {target.name}"
        )
    return HttpResponseRedirect(reverse("inventory_list") + "#stock-by-branch")
