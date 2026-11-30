from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .auth import role_required
from .models import Tenant, TenantModule, User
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
    tenants = Tenant.objects.all().order_by("name")
    return render(
        request,
        "admin/superadmin_dashboard.html",
        {"tenants": tenants, "module_registry": MODULE_REGISTRY},
    )


@superadmin_only
def superadmin_tenant_detail(request, tenant_id):
    tenant = get_object_or_404(Tenant, pk=tenant_id)
    ensure_tenant_modules(tenant)
    modules = TenantModule.objects.filter(tenant=tenant).order_by("module")
    users = User.objects.filter(tenant=tenant).select_related("role").order_by("email")
    return render(
        request,
        "admin/superadmin_tenant_detail.html",
        {
            "tenant": tenant,
            "modules": modules,
            "users": users,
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
    messages.success(request, f"Módulo {module} {'activado' if obj.enabled else 'desactivado'}")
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
