"""Public order-queue screen for a TV at the pickup counter: /cola/<token>/."""

from __future__ import annotations

import secrets

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.branches import branch_scope
from gourmet.apps.accounts.models import Branch, Tenant
from gourmet.apps.accounts.tenancy import current_tenant

from .services import OrderService


def _board_tenant(request: HttpRequest, token: str) -> Tenant:
    # An empty token never matches: the screen is off until one is generated.
    tenant = Tenant.objects.filter(queue_token=token, is_active=True).first()
    if not token or tenant is None:
        raise Http404
    request.tenant = tenant  # type: ignore[attr-defined]  # branding
    return tenant


def _board_branch(request: HttpRequest, tenant: Tenant) -> Branch:
    """One screen per branch (``?sucursal=``); the first branch by default."""
    slug = request.GET.get("sucursal", "")
    branch = Branch.objects.filter(tenant=tenant, slug=slug, is_active=True).first()
    return branch or Branch.default_for(tenant.pk)


def queue_display(request: HttpRequest, token: str) -> HttpResponse:
    tenant = _board_tenant(request, token)
    branch = _board_branch(request, tenant)
    with branch_scope(branch):
        return render(
            request,
            "pos/queue/display.html",
            {
                "token": token,
                "branch_slug": request.GET.get("sucursal", ""),
                **OrderService.pickup_queue(tenant),
            },
        )


def queue_board(request: HttpRequest, token: str) -> HttpResponse:
    """Board fragment polled by the display."""
    tenant = _board_tenant(request, token)
    with branch_scope(_board_branch(request, tenant)):
        return render(
            request, "pos/queue/_board.html", OrderService.pickup_queue(tenant)
        )


@role_required("admin")
def queue_settings(request: HttpRequest) -> HttpResponse:
    tenant = current_tenant(request)
    if tenant is None:
        messages.error(request, "Entra con un usuario de restaurante.")
        return redirect("dashboard")
    if request.method == "POST":
        action = request.POST.get("action")
        tenant.queue_token = secrets.token_urlsafe(16) if action == "new" else ""
        tenant.save(update_fields=["queue_token"])
        log_audit(request, "tenant.queue_token", tenant.name, action or "off")
        messages.success(
            request,
            "Nueva URL de pantalla generada; la anterior dejó de funcionar"
            if tenant.queue_token
            else "Pantalla de cola apagada",
        )
        return redirect("queue_settings")
    url = (
        request.build_absolute_uri(reverse("queue_display", args=[tenant.queue_token]))
        if tenant.queue_token
        else ""
    )
    branch = getattr(request, "branch", None)
    several = Branch.objects.filter(tenant=tenant, is_active=True).count() > 1
    if url and branch is not None and several:
        url = f"{url}?sucursal={branch.slug}"  # each branch has its own screen
    return render(
        request,
        "pos/queue/settings.html",
        {
            "tenant": tenant,
            "url": url,
            "screen_branch": branch if several else None,
            **OrderService.pickup_queue(tenant),
        },
    )
