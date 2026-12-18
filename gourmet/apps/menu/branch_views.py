"""Menu of this branch: which shared products it sells, and at what price."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required

from .models import BranchProduct, Product


def _price(raw: str) -> Decimal | None:
    """Pesos as typed in Colombia: "12.000", "$12000" or "12000,50"."""
    raw = raw.strip().replace("$", "").replace(" ", "").replace(".", "")
    raw = raw.replace(",", ".")
    if not raw:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError(f"Precio inválido: {raw}") from None
    if value < 0 or not value.is_finite():
        raise ValueError(f"Precio inválido: {raw}")
    return value.quantize(Decimal("0.01"))


@role_required("admin")
def branch_menu_settings(request: HttpRequest) -> HttpResponse:
    branch = getattr(request, "branch", None)
    if branch is None:
        messages.error(
            request, "El menú por sucursal se edita con un usuario del restaurante."
        )
        return redirect("dashboard")
    products = (
        Product.objects.filter(tenant_id=branch.tenant_id)
        .select_related("category")
        .order_by("category__sort_order", "category__name", "sort_order", "name")
    )
    current = {s.product_id: s for s in BranchProduct.objects.filter(branch=branch)}
    if request.method == "POST":
        try:
            changes = 0
            with transaction.atomic():
                for product in products:
                    available = request.POST.get(f"available_{product.pk}") == "on"
                    price = _price(request.POST.get(f"price_{product.pk}", ""))
                    if price == product.price:
                        price = None  # same as the company: follow its changes
                    row = current.get(product.pk)
                    if available and price is None:
                        if row is not None:
                            row.delete()
                            changes += 1
                        continue
                    if row is None or (row.is_available, row.price) != (
                        available,
                        price,
                    ):
                        BranchProduct.objects.update_or_create(
                            product=product,
                            branch=branch,
                            defaults={"is_available": available, "price": price},
                        )
                        changes += 1
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            log_audit(request, "branch.menu", branch.name, f"{changes} cambios")
            messages.success(request, f"Menú de {branch.name} guardado")
        return redirect("branch_menu_settings")
    rows = [
        {
            "product": p,
            "available": current[p.pk].is_available if p.pk in current else True,
            "price": current[p.pk].price if p.pk in current else None,
        }
        for p in products
    ]
    return render(
        request, "pos/menu/branch_menu.html", {"branch": branch, "rows": rows}
    )
