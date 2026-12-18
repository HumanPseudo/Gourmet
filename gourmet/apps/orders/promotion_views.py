from __future__ import annotations

from datetime import date, time
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.tenancy import current_tenant
from gourmet.apps.menu.models import Category, Product

from .models import Order, Promotion, PromotionComboItem
from .services import OrderService


def _scoped(request: HttpRequest):
    tenant = current_tenant(request)
    qs = Promotion.objects.select_related(
        "category", "product", "get_product", "get_category"
    ).prefetch_related("combo_items__product")
    return qs.filter(tenant=tenant) if tenant is not None else qs


COMBO_ROWS = 4


def _tenant_qs(model, request: HttpRequest):
    tenant = current_tenant(request)
    qs = model.objects.all()
    return qs.filter(tenant=tenant) if tenant is not None else qs


def _pick(model, request: HttpRequest, raw: str | None, errors: list[str]):
    """Id of a product/category of this tenant, or None; foreign ids are errors."""
    if not raw:
        return None
    try:
        if _tenant_qs(model, request).filter(pk=raw).exists():
            return raw
    except (ValueError, ValidationError):
        pass
    errors.append("Producto o categoría inválido.")
    return None


def _small_int(raw: str | None, default: int = 1) -> int:
    return int(raw) if raw and raw.isdigit() and 0 < int(raw) < 100 else default


def _parse(request: HttpRequest) -> tuple[dict, list[str]]:
    post = request.POST
    errors: list[str] = []
    data: dict = {
        "name": post.get("name", "").strip()[:100],
        "kind": post.get("kind", Promotion.Kind.PERCENT),
        "code": post.get("code", "").strip().upper()[:30],
        "weekdays": "".join(sorted(set(post.getlist("weekdays")) & set("0123456"))),
    }
    data["category_id"] = _pick(Category, request, post.get("category"), errors)
    if not data["name"]:
        errors.append("Ponle un nombre a la promoción.")
    if data["kind"] not in Promotion.Kind.values:
        errors.append("Tipo de descuento inválido.")
    percent_like = data["kind"] in (Promotion.Kind.PERCENT, Promotion.Kind.BUY_GET)
    try:
        data["value"] = Decimal(post.get("value", ""))
        if data["value"] <= 0 or (percent_like and data["value"] > 100):
            raise InvalidOperation
    except InvalidOperation:
        errors.append("El valor debe ser mayor que 0 (y máximo 100 si es %).")
    combo: list[tuple[str, int]] = []
    if data["kind"] == Promotion.Kind.BUY_GET:
        data["product_id"] = _pick(Product, request, post.get("product"), errors)
        data["get_product_id"] = _pick(
            Product, request, post.get("get_product"), errors
        )
        data["get_category_id"] = _pick(
            Category, request, post.get("get_category"), errors
        )
        data["buy_qty"] = _small_int(post.get("buy_qty"))
        data["get_qty"] = _small_int(post.get("get_qty"))
    elif data["kind"] == Promotion.Kind.COMBO:
        for n in range(1, COMBO_ROWS + 1):
            pid = _pick(Product, request, post.get(f"combo_product_{n}"), errors)
            if pid and pid not in {p for p, _ in combo}:
                combo.append((pid, _small_int(post.get(f"combo_qty_{n}"))))
        if not combo:
            errors.append("Un combo necesita al menos un producto.")
    data["combo"] = combo
    data["requirement"] = post.get("requirement", "").strip()[:150]
    data["min_guests"] = _small_int(post.get("min_guests"), default=0)
    try:
        data["min_subtotal"] = max(
            Decimal(post.get("min_subtotal") or "0"), Decimal("0")
        )
    except InvalidOperation:
        errors.append("Gasto mínimo inválido.")
        data["min_subtotal"] = Decimal("0")
    data["birthday_only"] = post.get("birthday_only") == "on"
    data["channel"] = post.get("channel", "")
    if data["channel"] not in ("", *Order.Source.values):
        errors.append("Canal inválido.")
    for field, parser in (
        ("start_time", time.fromisoformat),
        ("end_time", time.fromisoformat),
        ("valid_from", date.fromisoformat),
        ("valid_until", date.fromisoformat),
    ):
        raw = post.get(field, "")
        try:
            data[field] = parser(raw) if raw else None
        except ValueError:
            errors.append(f"Fecha u hora inválida: {raw}")
    if bool(data.get("start_time")) != bool(data.get("end_time")):
        errors.append("Para un horario pon hora de inicio y de fin.")
    raw_visits = post.get("min_visits", "")
    data["min_visits"] = int(raw_visits) if raw_visits.isdigit() else 0
    raw_max = post.get("max_uses", "")
    data["max_uses"] = int(raw_max) if raw_max.isdigit() and int(raw_max) > 0 else None
    return data, errors


@role_required("admin")
def promotion_list(request):
    tenant = current_tenant(request)
    if request.method == "POST":
        data, errors = _parse(request)
        if data["code"] and (
            _scoped(request).filter(code__iexact=data["code"]).exists()
        ):
            errors.append("Ya existe una promoción con ese código.")
        if errors:
            for error in errors:
                messages.error(request, error)
        else:
            combo = data.pop("combo")
            promo = Promotion.objects.create(tenant=tenant, **data)
            PromotionComboItem.objects.bulk_create(
                PromotionComboItem(promotion=promo, product_id=pid, quantity=qty)
                for pid, qty in combo
            )
            log_audit(request, "promotion.created", promo.name)
            messages.success(request, f"Promoción «{promo.name}» creada")
        return redirect("promotion_list")
    categories = Category.objects.all()
    if tenant is not None:
        categories = categories.filter(tenant=tenant)
    return render(
        request,
        "pos/promotions/promotion_list.html",
        {
            "promotions": _scoped(request),
            "categories": categories.order_by("name"),
            "products": _tenant_qs(Product, request).order_by("name"),
            "combo_rows": range(1, COMBO_ROWS + 1),
            "weekdays": list(enumerate(Promotion.WEEKDAY_LABELS)),
            "kinds": Promotion.Kind.choices,
        },
    )


@role_required("waiter", "admin")
@require_POST
def order_confirm_promotion(request, order_id):
    """Staff checked the customer action (followed us, left a review…)."""
    tenant = current_tenant(request)
    promotion_id = None if request.POST.get("remove") else request.POST.get("promotion")
    try:
        order = OrderService.confirm_promotion(order_id, promotion_id, tenant=tenant)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        if promotion_id and order.confirmed_promotion:
            log_audit(
                request,
                "order.promotion_confirmed",
                str(order_id)[:8],
                order.confirmed_promotion.name,
            )
            if order.promotion_id == order.confirmed_promotion_id:
                messages.success(request, f"Promoción aplicada: {order.promotion}")
            else:
                messages.info(
                    request,
                    "Confirmada, pero no aplica (condiciones) o hay otra mayor.",
                )
        else:
            messages.success(request, "Promoción quitada")
    return redirect("order_detail", order_id=order_id)


@role_required("waiter", "admin")
@require_POST
def order_set_guests(request, order_id):
    raw = request.POST.get("guests", "")
    if raw.isdigit():
        OrderService.set_guests(order_id, int(raw), tenant=current_tenant(request))
    return redirect("order_detail", order_id=order_id)


@role_required("admin")
@require_POST
def promotion_toggle(request, promotion_id):
    promo = get_object_or_404(_scoped(request), pk=promotion_id)
    promo.is_active = not promo.is_active
    promo.save(update_fields=["is_active"])
    log_audit(
        request, "promotion.toggled", promo.name, "on" if promo.is_active else "off"
    )
    return redirect("promotion_list")


@role_required("admin")
@require_POST
def promotion_delete(request, promotion_id):
    promo = get_object_or_404(_scoped(request), pk=promotion_id)
    log_audit(request, "promotion.deleted", promo.name)
    promo.delete()
    messages.success(request, "Promoción eliminada")
    return redirect("promotion_list")


@role_required("waiter", "admin")
@require_POST
def order_set_customer(request, order_id):
    """Link an open order to a customer by phone (created if new)."""
    from gourmet.apps.customers.services import find_or_create

    tenant = current_tenant(request)
    order = get_object_or_404(
        Order.objects.filter(**({"tenant": tenant} if tenant else {})),
        pk=order_id,
        status=Order.Status.OPEN,
    )
    customer = find_or_create(
        order.tenant, request.POST.get("phone", ""), request.POST.get("name", "")
    )
    if customer is None:
        messages.error(request, "Escribe un teléfono válido (mínimo 7 dígitos).")
    else:
        order.customer = customer
        order.customer_name = order.customer_name or customer.name
        order.save(update_fields=["customer", "customer_name"])
        OrderService.checkout(order.pk, tenant=tenant)  # frequent-customer promos
        messages.success(request, f"Cliente: {customer.name}")
    return redirect("order_detail", order_id=order_id)


@role_required("waiter", "admin")
@require_POST
def order_redeem_points(request, order_id):
    tenant = current_tenant(request)
    get_object_or_404(
        Order.objects.filter(**({"tenant": tenant} if tenant else {})),
        pk=order_id,
        status=Order.Status.OPEN,
    )
    raw = request.POST.get("points", "0").strip()
    try:
        points = int(raw) if raw else 0
        order = OrderService.redeem_points(order_id, points, tenant=tenant)
    except ValueError as exc:
        messages.error(request, str(exc) if "puntos" in str(exc) else "Número inválido")
    else:
        log_audit(request, "order.points", str(order_id)[:8], str(points))
        messages.success(
            request,
            f"Puntos canjeados: {points} (−${order.points_discount:,.0f})".replace(
                ",", "."
            )
            if points
            else "Canje de puntos quitado",
        )
    return redirect("order_detail", order_id=order_id)


@role_required("waiter", "admin")
@require_POST
def order_apply_coupon(request, order_id):
    tenant = current_tenant(request)
    get_object_or_404(
        Order.objects.filter(**({"tenant": tenant} if tenant else {})),
        pk=order_id,
        status=Order.Status.OPEN,
    )
    code = "" if request.POST.get("remove") else request.POST.get("code", "")
    try:
        order = OrderService.apply_coupon(order_id, code, tenant=tenant)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        if code:
            log_audit(request, "order.coupon", str(order_id)[:8], code)
            if order.promotion and order.coupon_code.upper() == (
                order.promotion.code.upper()
            ):
                messages.success(request, f"Cupón aplicado: {order.promotion.name}")
            else:
                messages.info(
                    request,
                    "Cupón válido, pero ya hay una promoción con mayor descuento.",
                )
        else:
            messages.success(request, "Cupón quitado")
    return redirect("order_detail", order_id=order_id)
