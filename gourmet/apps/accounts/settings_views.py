"""Settings hub for a restaurant admin: /pos/configuracion/."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from gourmet.apps.inventory.models import DEFAULT_WASTE_REASONS, WasteReason
from gourmet.apps.menu.models import CategoryAvailabilityRule

from .audit import log_audit
from .auth import role_required
from .models import Tenant
from .settings_forms import DAYS, BrandForm, MenuRuleForm, OperationForm
from .tenancy import current_tenant

FORMS = {"brand": BrandForm, "operation": OperationForm}


def _tenant_or_redirect(request: HttpRequest) -> Tenant | None:
    tenant = current_tenant(request)
    if tenant is None:
        messages.error(
            request, "La configuración es por restaurante: entra con su usuario."
        )
    return tenant


def _changes(form: Any) -> str:
    return ", ".join(sorted(form.changed_data)) or "sin cambios"


DAY_LABELS = ("Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do")


def _rules(tenant: Tenant) -> list[CategoryAvailabilityRule]:
    rules = list(
        CategoryAvailabilityRule.objects.filter(category__tenant=tenant)
        .select_related("category")
        .order_by("category__name", "sort_order", "name")
    )
    for rule in rules:
        days = [getattr(rule, day) for day in DAYS]
        rule.days_label = (  # type: ignore[attr-defined]
            "Todos los días"
            if all(days)
            else " ".join(lbl for lbl, on in zip(DAY_LABELS, days, strict=True) if on)
        )
    return rules


@role_required("admin")
def settings_hub(request: HttpRequest) -> HttpResponse:
    tenant = _tenant_or_redirect(request)
    if tenant is None:
        return redirect("dashboard")
    bound: dict[str, Any] = {}
    if request.method == "POST":
        section = request.POST.get("section", "")
        form_class = FORMS.get(section)
        if form_class is None:
            return HttpResponse(status=400)
        form = form_class(request.POST, request.FILES, instance=tenant)
        if form.is_valid():
            form.save()
            log_audit(request, f"settings.{section}", tenant.name, _changes(form))
            messages.success(request, "Configuración guardada")
            return redirect("settings_hub")
        bound[section] = form
        tenant.refresh_from_db()  # the failed form mutated the instance
    return render(
        request,
        "pos/settings/hub.html",
        {
            "tenant": tenant,
            "brand_form": bound.get("brand") or BrandForm(instance=tenant),
            "operation_form": bound.get("operation") or OperationForm(instance=tenant),
            "rule_form": MenuRuleForm(tenant=tenant),
            "rules": _rules(tenant),
            "waste_reasons": WasteReason.objects.filter(tenant=tenant),
            "default_waste_reasons": DEFAULT_WASTE_REASONS,
        },
    )


@role_required("admin")
@require_POST
def waste_reason_add(request: HttpRequest) -> HttpResponse:
    tenant = _tenant_or_redirect(request)
    if tenant is None:
        return redirect("dashboard")
    name = request.POST.get("name", "").strip()[:80]
    if name:
        duplicate = WasteReason.objects.filter(tenant=tenant, name__iexact=name)
        try:
            if duplicate.exists():
                raise IntegrityError
            with transaction.atomic():  # a concurrent duplicate hits the constraint
                WasteReason.objects.create(tenant=tenant, name=name)
        except IntegrityError:
            messages.error(request, f"«{name}» ya existe")
        else:
            log_audit(request, "settings.waste_reason_add", name)
    return redirect("/pos/configuracion/#merma")


@role_required("admin")
@require_POST
def waste_reason_delete(request: HttpRequest, reason_id: UUID) -> HttpResponse:
    reason = get_object_or_404(
        WasteReason, pk=reason_id, tenant=current_tenant(request)
    )
    log_audit(request, "settings.waste_reason_delete", reason.name)
    reason.delete()  # past waste movements keep the reason as text
    return redirect("/pos/configuracion/#merma")


@role_required("admin")
@require_POST
def menu_rule_add(request: HttpRequest) -> HttpResponse:
    tenant = _tenant_or_redirect(request)
    if tenant is None:
        return redirect("dashboard")
    form = MenuRuleForm(request.POST, tenant=tenant)
    if form.is_valid():
        rule = form.save()
        log_audit(request, "settings.menu_rule_add", str(rule))
        messages.success(request, f"Regla «{rule.name}» creada")
    else:
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, str(error))
    return redirect("/pos/configuracion/#menu")


def _rule(request: HttpRequest, rule_id: UUID) -> CategoryAvailabilityRule:
    return get_object_or_404(
        CategoryAvailabilityRule.objects.select_related("category"),
        pk=rule_id,
        category__tenant=current_tenant(request),
    )


@role_required("admin")
@require_POST
def menu_rule_toggle(request: HttpRequest, rule_id: UUID) -> HttpResponse:
    rule = _rule(request, rule_id)
    rule.is_active = not rule.is_active
    rule.save(update_fields=["is_active", "updated_at"])
    log_audit(request, "settings.menu_rule_toggle", str(rule), str(rule.is_active))
    return redirect("/pos/configuracion/#menu")


@role_required("admin")
@require_POST
def menu_rule_delete(request: HttpRequest, rule_id: UUID) -> HttpResponse:
    rule = _rule(request, rule_id)
    log_audit(request, "settings.menu_rule_delete", str(rule))
    rule.delete()
    return redirect("/pos/configuracion/#menu")
