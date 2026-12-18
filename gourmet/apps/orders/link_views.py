"""Public order link for social media: /pedir/<slug>/.

Customers order for pickup (or delivery, if the restaurant offers it) without
a table. The menu, option modal and session cart are the ones of the QR flow;
only the checkout asks for contact details.
"""

from __future__ import annotations

import io
from datetime import timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote
from uuid import UUID

import qrcode  # type: ignore
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.branches import branch_scope
from gourmet.apps.accounts.models import Branch, Tenant
from gourmet.apps.accounts.net import client_ip
from gourmet.apps.accounts.tenancy import current_tenant
from gourmet.apps.customers.models import normalize_phone
from gourmet.apps.menu import branch_menu
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.menu.services import MenuAvailabilityService, MenuOptionService

from .models import Order
from .services import OrderService, tax_rate_for
from .views import (
    MAX_CART_QTY,
    _cart_context,
    _get_cart_lines,
    _overall_label,
    _save_cart_lines,
    cart_add_line,
    cart_key,
    option_groups,
)

LINK_MAX_PER_HOUR = 5
SESSION_ORDERS = "link_orders"


def _link_tenant(request: HttpRequest, slug: str) -> Tenant:
    tenant = Tenant.objects.filter(
        slug=slug, is_active=True, order_link_enabled=True
    ).first()
    if tenant is None:
        raise Http404
    request.tenant = tenant  # type: ignore[attr-defined]  # branding
    return tenant


def _link_branch(request: HttpRequest, tenant: Tenant, slug: str) -> Branch | None:
    """Branch the customer orders from: the only one, ``?sucursal=``, or their pick.

    ``None`` means the company has several and the customer has not chosen yet.
    """
    branches = list(Branch.objects.filter(tenant=tenant, is_active=True))
    if len(branches) == 1:
        return branches[0]
    by_slug = {b.slug: b for b in branches}
    key = f"link_branch:{slug}"
    wanted = request.GET.get("sucursal", "")
    if wanted in by_slug:
        request.session[key] = wanted
        return by_slug[wanted]
    return by_slug.get(request.session.get(key, ""))


def _key(slug: str) -> str:
    return f"@{slug}"


def _cart(request: HttpRequest, slug: str) -> dict[str, Any]:
    return {**_cart_context(request, _key(slug)), "link_slug": slug}


def _render_cart(request: HttpRequest, slug: str) -> HttpResponse:
    return render(request, "pos/customer/_cart_summary.html", _cart(request, slug))


def link_menu(request: HttpRequest, slug: str) -> HttpResponse:
    tenant = _link_tenant(request, slug)
    branch = _link_branch(request, tenant, slug)
    if branch is None:
        return render(
            request,
            "pos/customer/link_branch_pick.html",
            {
                "branches": Branch.objects.filter(tenant=tenant, is_active=True),
                "link_slug": slug,
            },
        )
    now = timezone.localtime()
    categories = [
        c
        for c in Category.objects.filter(tenant=tenant, is_active=True)
        .prefetch_related("availability_rules")
        .order_by("sort_order", "name")
        if MenuAvailabilityService.is_category_available(c, now)
    ]
    products = branch_menu.for_branch(
        Product.objects.filter(tenant=tenant, category__in=categories)
        .select_related("category")
        .prefetch_related("tags")
        .order_by("category__sort_order", "sort_order", "name"),
        branch,
    )
    return render(
        request,
        "pos/customer/customer_menu.html",
        {
            "products": products,
            "categories": categories,
            "last_link_order": (request.session.get(SESSION_ORDERS) or [None])[-1],
            "link_branch": branch,
            **_cart(request, slug),
        },
    )


def link_product_modal(
    request: HttpRequest, slug: str, product_id: UUID
) -> HttpResponse:
    tenant = _link_tenant(request, slug)
    product = get_object_or_404(
        Product.objects.select_related("category").prefetch_related("tags"),
        pk=product_id,
        tenant=tenant,
    )
    branch = _link_branch(request, tenant, slug)
    product.branch_price = branch_menu.price_for(  # type: ignore[attr-defined]
        product, branch
    )
    orderable = MenuAvailabilityService.is_product_orderable(
        product, timezone.localtime()
    ) and branch_menu.sold_in(product, branch)
    attachments = MenuOptionService.get_product_attachments(product)
    groups, conditions = option_groups(attachments)
    return render(
        request,
        "pos/_product_modal.html",
        {
            "product": product,
            "attachments": attachments,
            "orderable": orderable,
            "modal_config": {
                "product_id": str(product.pk),
                "submit_url": reverse("link_add", args=[slug]),
                "item_id": "",
                "base_price": str(product.shown_price),
                "orderable": orderable,
                "groups": groups,
                "conditions": conditions,
            },
            "edit_item": None,
            "preselected": [],
            "edit_quantity": 1,
        },
    )


@require_POST
def link_add(request: HttpRequest, slug: str) -> HttpResponse:
    tenant = _link_tenant(request, slug)
    try:
        product_id = UUID(request.POST.get("product_id", ""))
        quantity = int(request.POST.get("quantity", "1"))
    except (TypeError, ValueError):
        return HttpResponse(status=400)
    product = Product.objects.filter(pk=product_id, tenant=tenant).first()
    if product is None or not 1 <= quantity <= MAX_CART_QTY:
        return HttpResponse(status=400)
    options = request.POST.getlist("option_values")
    if not cart_add_line(request, _key(slug), product, quantity, options):
        return HttpResponse(status=400)
    return _render_cart(request, slug)


@require_POST
def link_remove(request: HttpRequest, slug: str) -> HttpResponse:
    _link_tenant(request, slug)
    line_id = request.POST.get("line_id", "")
    lines = [
        line
        for line in _get_cart_lines(request, _key(slug))
        if line.get("line_id") != line_id
    ]
    _save_cart_lines(request, _key(slug), lines)
    return _render_cart(request, slug)


def _checkout_errors(tenant: Tenant, data: Any) -> list[str]:
    errors = []
    if not data.get("customer_name", "").strip():
        errors.append("Escribe tu nombre.")
    if not 7 <= len(normalize_phone(data.get("customer_phone", ""))) <= 15:
        errors.append("Escribe un teléfono válido.")
    fulfillment = data.get("fulfillment", "")
    allowed = [Order.Fulfillment.PICKUP]
    if tenant.order_link_delivery:
        allowed.append(Order.Fulfillment.DELIVERY)
    if fulfillment not in allowed:
        errors.append("Elige cómo recibir el pedido.")
    if (
        fulfillment == Order.Fulfillment.DELIVERY
        and not data.get("delivery_address", "").strip()
    ):
        errors.append("Escribe la dirección de entrega.")
    if not data.get("consent"):
        errors.append("Debes aceptar el tratamiento de tus datos.")
    return errors


def _tax_preview(cart_lines: list[dict], tenant: Tenant) -> Decimal:
    """Tax the checkout will add, so the customer sees the final total."""
    types = dict(
        Product.objects.filter(
            pk__in=[line["product_id"] for line in cart_lines]
        ).values_list("pk", "tax_type")
    )
    return sum(
        (
            line["total"]
            * tax_rate_for(types.get(UUID(line["product_id"]), ""), tenant)
            for line in cart_lines
        ),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))


def link_checkout(request: HttpRequest, slug: str) -> HttpResponse:
    tenant = _link_tenant(request, slug)
    branch = _link_branch(request, tenant, slug)
    cart = _cart(request, slug)
    if not cart["cart_count"] or branch is None:
        return redirect("link_menu", slug=slug)
    errors: list[str] = []
    if request.method == "POST":
        errors = _checkout_errors(tenant, request.POST)
        if cart["has_invalid"]:
            errors.append("Hay productos que ya no están disponibles.")
        ip = client_ip(request) or None
        recent = Order.objects.filter(
            source=Order.Source.LINK,
            client_ip=ip,
            created_at__gte=timezone.now() - timedelta(hours=1),
        ).count()
        if recent >= LINK_MAX_PER_HOUR:
            errors = ["Demasiados pedidos desde esta conexión. Escríbenos, por favor."]
        if not errors:
            data = request.POST
            delivery = data["fulfillment"] == Order.Fulfillment.DELIVERY
            try:
                with branch_scope(branch):  # the order lands in the chosen branch
                    order = OrderService.create_link_order(
                        tenant,
                        _get_cart_lines(request, _key(slug)),
                        customer_name=data["customer_name"].strip()[:100],
                        customer_phone=data["customer_phone"],
                        fulfillment=data["fulfillment"],
                        delivery_address=(
                            data.get("delivery_address", "").strip()[:250]
                            if delivery
                            else ""
                        ),
                        notes=data.get("notes", "").strip()[:300],
                        client_ip=ip,
                    )
            except ValueError as exc:
                errors = [str(exc)]
            else:
                request.session.pop(cart_key(_key(slug)), None)
                ids = request.session.get(SESSION_ORDERS, [])
                request.session[SESSION_ORDERS] = [*ids, str(order.pk)][-20:]
                return redirect("link_order_status", slug=slug, order_id=order.pk)
    return render(
        request,
        "pos/customer/link_checkout.html",
        {
            **cart,
            "errors": errors,
            "form": {
                field: request.POST.get(field, "")
                for field in (
                    "customer_name",
                    "customer_phone",
                    "fulfillment",
                    "delivery_address",
                    "notes",
                    "consent",
                )
            },
            "delivery_enabled": tenant.order_link_delivery,
            "link_branch": branch,
            "tax": (tax := _tax_preview(cart["cart_lines"], tenant)),
            "grand_total": cart["cart_total"] + tax,
        },
    )


def link_order_status(request: HttpRequest, slug: str, order_id: UUID) -> HttpResponse:
    tenant = _link_tenant(request, slug)
    if str(order_id) not in request.session.get(SESSION_ORDERS, []):
        raise Http404
    order = get_object_or_404(
        Order.objects.select_related("promotion").prefetch_related("items"),
        pk=order_id,
        tenant=tenant,
        source=Order.Source.LINK,
    )
    number = str(order.pk)[:8].upper()
    whatsapp = ""
    if tenant.whatsapp_phone:
        text = f"Hola, hice el pedido #{number} a nombre de {order.customer_name}."
        whatsapp = f"https://wa.me/{tenant.whatsapp_phone}?text={quote(text)}"
    return render(
        request,
        "pos/customer/link_status.html",
        {
            "order": order,
            "number": number,
            "label": _overall_label(order),
            "items": [i for i in order.items.all() if i.status != "cancelled"],
            "whatsapp": whatsapp,
            "tax": order.total - order.subtotal,
            "link_slug": slug,
        },
    )


def _public_url(request: HttpRequest, tenant: Tenant, branch: str = "") -> str:
    url = request.build_absolute_uri(reverse("link_menu", args=[tenant.slug]))
    return f"{url}?sucursal={branch}" if branch else url


@role_required("admin")
def link_settings(request: HttpRequest) -> HttpResponse:
    """Where the restaurant turns the link on and copies it for its bio."""
    tenant = current_tenant(request)
    if tenant is None:
        messages.error(request, "Entra con un usuario de restaurante.")
        return redirect("dashboard")
    if request.method == "POST":
        tenant.order_link_enabled = bool(request.POST.get("enabled"))
        tenant.order_link_delivery = bool(request.POST.get("delivery"))
        phone = "".join(ch for ch in request.POST.get("whatsapp", "") if ch.isdigit())
        if len(phone) == 10:
            phone = f"57{phone}"  # Colombian mobile without country code
        tenant.whatsapp_phone = phone[:20]
        tenant.save(
            update_fields=[
                "order_link_enabled",
                "order_link_delivery",
                "whatsapp_phone",
            ]
        )
        log_audit(
            request,
            "tenant.order_link",
            tenant.name,
            f"on={tenant.order_link_enabled} domicilio={tenant.order_link_delivery}",
        )
        messages.success(request, "Link de pedidos actualizado")
        return redirect("link_settings")
    orders = (
        Order.objects.filter(tenant=tenant, source=Order.Source.LINK)
        .order_by("-created_at")
        .prefetch_related("items")[:20]
    )
    branches = list(Branch.objects.filter(tenant=tenant, is_active=True))
    return render(
        request,
        "pos/orders/link_settings.html",
        {
            "tenant": tenant,
            "url": _public_url(request, tenant),
            "orders": orders,
            # With several branches, one link per branch skips the branch picker.
            "branch_links": [
                (b, _public_url(request, tenant, b.slug)) for b in branches
            ]
            if len(branches) > 1
            else [],
        },
    )


@role_required("admin")
def link_qr(request: HttpRequest) -> HttpResponse:
    tenant = current_tenant(request)
    if tenant is None:
        raise Http404
    buf = io.BytesIO()
    branch = (
        Branch.objects.filter(
            tenant=tenant, slug=request.GET.get("sucursal", ""), is_active=True
        )
        .values_list("slug", flat=True)
        .first()
        or ""
    )
    qrcode.make(_public_url(request, tenant, branch), box_size=12, border=2).save(buf)
    response = HttpResponse(buf.getvalue(), content_type="image/png")
    name = "-".join(filter(None, ["pedidos", tenant.slug, branch]))
    response["Content-Disposition"] = f'attachment; filename="{name}.png"'
    return response
