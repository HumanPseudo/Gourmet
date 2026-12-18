from __future__ import annotations

import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .audit import log_audit
from .auth import role_required
from .branches import create_branch, deactivate_problem
from .models import FONT_PAIRS, Branch, Role, Tenant, TenantModule, User
from .tenancy import MODULE_REGISTRY, ensure_tenant_modules, tenant_module_map


def _superadmin_required(view):
    return login_required(role_required()(lambda r, *a, **k: view(r, *a, **k)))


def superadmin_only(view):
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            return render(request, "errors/403.html", status=403)
        return view(request, *args, **kwargs)

    return wrapper


def tenant_admin_only(view):
    @role_required("admin", module=None)
    def wrapper(request, *args, **kwargs):
        if request.user.is_superuser:
            return render(request, "errors/403.html", status=403)
        return view(request, *args, **kwargs)

    return wrapper


@superadmin_only
def superadmin_dashboard(request):
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        slug = (request.POST.get("slug") or "").strip()
        domain = (request.POST.get("domain") or "").strip().lower()
        if not name or not slug:
            messages.error(request, "Nombre y slug son requeridos")
        elif Tenant.objects.filter(slug=slug).exists():
            messages.error(request, "El slug ya existe")
        else:
            tenant = Tenant.objects.create(
                name=name, slug=slug, domain=domain, business_name=name
            )
            ensure_tenant_modules(tenant)
            messages.success(request, f"Tenant {tenant.name} creado")
            return redirect("superadmin_tenant_detail", tenant_id=tenant.id)
    tenants = Tenant.objects.all().order_by("name")
    active_tenant_id = request.session.get("active_tenant_id")
    return render(
        request,
        "admin/superadmin_dashboard.html",
        {
            "tenants": tenants,
            "module_registry": MODULE_REGISTRY,
            "active_tenant_id": str(active_tenant_id) if active_tenant_id else "",
        },
    )


DEFAULT_ACCENT = "#8a6a43"


@superadmin_only
def superadmin_tenant_detail(request, tenant_id):
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    ensure_tenant_modules(tenant)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "update_tenant":
            tenant.name = (request.POST.get("name") or tenant.name).strip()
            tenant.slug = (request.POST.get("slug") or tenant.slug).strip()
            tenant.domain = (request.POST.get("domain") or "").strip().lower()
            tenant.business_name = (request.POST.get("business_name") or "").strip()
            tenant.business_nit = (request.POST.get("business_nit") or "").strip()
            fiscal_before = (old_nit, old_regime) = (
                Tenant.objects.filter(pk=tenant.pk)
                .values_list("business_nit", "tax_regime")
                .get()
            )
            regime = request.POST.get("tax_regime", tenant.tax_regime)
            if regime in Tenant.TaxRegime.values:
                tenant.tax_regime = regime
            tenant.auto_close_minutes = int(
                request.POST.get("auto_close_minutes") or tenant.auto_close_minutes
            )
            tenant.is_active = request.POST.get("is_active") == "on"
            for field in ("loyalty_points_per_1000", "loyalty_point_value"):
                raw = (request.POST.get(field) or "").strip()
                setattr(tenant, field, int(raw) if raw.isdigit() else None)
            accent = (request.POST.get("accent_color") or "").strip().lower()
            # The colour picker always submits a value; the default means "none".
            tenant.accent_color = "" if accent == DEFAULT_ACCENT else accent
            if request.POST.get("remove_logo") == "on":
                tenant.logo = None
            if request.FILES.get("logo"):
                tenant.logo = request.FILES["logo"]
            tenant.font_pair = request.POST.get("font_pair") or tenant.font_pair
            tenant.transfer_info = (request.POST.get("transfer_info") or "").strip()
            if request.POST.get("remove_transfer_qr") == "on":
                tenant.transfer_qr = None
            if request.FILES.get("transfer_qr"):
                tenant.transfer_qr = request.FILES["transfer_qr"]
            try:
                tenant.full_clean()
            except ValidationError as exc:
                for errors in exc.message_dict.values():
                    for error in errors:
                        messages.error(request, error)
                return redirect("superadmin_tenant_detail", tenant_id=tenant.id)
            tenant.save()
            if fiscal_before != (tenant.business_nit, tenant.tax_regime):
                # Fiscal data has DIAN consequences: keep who changed what.
                log_audit(
                    request,
                    "tenant.fiscal",
                    tenant.name,
                    f"nit {old_nit!r}->{tenant.business_nit!r} "
                    f"regimen {old_regime!r}->{tenant.tax_regime!r}",
                    tenant=tenant,  # visible in the restaurant's own audit log
                )
            messages.success(request, "Tenant actualizado")
            return redirect("superadmin_tenant_detail", tenant_id=tenant.id)
        if action == "create_branch":
            try:
                branch = create_branch(
                    tenant,
                    request.POST.get("branch_name", ""),
                    request.POST.get("branch_address", ""),
                )
            except ValueError as exc:
                messages.error(request, str(exc))
            else:
                log_audit(request, "branch.created", branch.name, tenant=tenant)
                messages.success(request, f"Sucursal {branch.name} creada")
            return redirect("superadmin_tenant_detail", tenant_id=tenant.id)
        if action == "toggle_branch":
            try:
                branch_id = uuid.UUID(request.POST.get("branch_id", ""))
            except ValueError:
                raise Http404 from None
            branch = get_object_or_404(Branch, pk=branch_id, tenant=tenant)
            problem = deactivate_problem(branch) if branch.is_active else None
            if problem:
                messages.error(request, problem)
            else:
                branch.is_active = not branch.is_active
                branch.save(update_fields=["is_active"])
                log_audit(
                    request,
                    "branch.activated" if branch.is_active else "branch.deactivated",
                    branch.name,
                    tenant=tenant,
                )
                messages.success(request, f"Sucursal {branch.name} actualizada")
            return redirect("superadmin_tenant_detail", tenant_id=tenant.id)
        if action == "create_user":
            email = (request.POST.get("email") or "").strip().lower()
            name = (request.POST.get("user_name") or "").strip()
            password = request.POST.get("password") or ""
            role_name = request.POST.get("role") or "admin"
            if not email or not password:
                messages.error(request, "Email y contraseña requeridos")
            elif User.objects.filter(email=email).exists():
                messages.error(request, "El email ya existe")
            else:
                role, _ = Role.objects.get_or_create(tenant=tenant, name=role_name)
                branch = Branch.objects.filter(
                    tenant=tenant, slug=request.POST.get("branch", "")
                ).first()  # empty: every branch of the company
                User.objects.create_user(
                    email=email,
                    password=password,
                    name=name,
                    tenant=tenant,
                    role=role,
                    branch=branch,
                    is_staff=True,
                )
                messages.success(request, f"Usuario {email} creado")
            return redirect("superadmin_tenant_detail", tenant_id=tenant.id)
    modules = TenantModule.objects.filter(tenant=tenant).order_by("module")
    users = (
        User.objects.filter(tenant=tenant)
        .select_related("role", "branch")
        .order_by("email")
    )
    roles = Role.objects.filter(tenant=tenant).order_by("name")
    return render(
        request,
        "admin/superadmin_tenant_detail.html",
        {
            "tenant": tenant,
            "font_pairs": [(k, v[0]) for k, v in FONT_PAIRS.items()],
            "tax_regimes": Tenant.TaxRegime.choices,
            "modules": modules,
            "users": users,
            "roles": roles,
            "branches": Branch.objects.filter(tenant=tenant),
            "module_registry": MODULE_REGISTRY,
        },
    )


@superadmin_only
@require_POST
def superadmin_toggle_module(request, tenant_id, module):
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    if module not in {k for k, _ in MODULE_REGISTRY}:
        messages.error(request, "Módulo inválido")
        return redirect("superadmin_tenant_detail", tenant_id=tenant.id)
    obj, _ = TenantModule.objects.get_or_create(
        tenant=tenant, module=module, defaults={"enabled": True}
    )
    obj.enabled = not obj.enabled
    obj.save(update_fields=["enabled"])
    messages.success(
        request, f"Módulo {module} {'activado' if obj.enabled else 'desactivado'}"
    )
    return redirect("superadmin_tenant_detail", tenant_id=tenant.id)


@superadmin_only
@require_POST
def superadmin_select_tenant(request, tenant_id):
    tenant = get_object_or_404(Tenant, pk=tenant_id, is_active=True)
    request.session["active_tenant_id"] = str(tenant.id)
    messages.success(request, f"Tenant activo: {tenant.name}")
    return redirect("superadmin_dashboard")


@tenant_admin_only
def tenant_admin_dashboard(request):
    tenant = request.tenant or request.user.tenant
    modules = tenant_module_map(tenant)
    users = User.objects.filter(tenant=tenant).select_related("role").order_by("email")
    return render(
        request,
        "admin/tenant_admin_dashboard.html",
        {
            "tenant": tenant,
            "modules": modules,
            "module_registry": MODULE_REGISTRY,
            "users": users,
        },
    )
