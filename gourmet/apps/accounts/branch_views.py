"""Branch switcher, consolidated reports and the branch template context."""

from __future__ import annotations

import functools
import uuid
from collections.abc import Callable
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from .audit import log_audit
from .branches import branch_scope
from .models import Branch

ALL = "todas"
SESSION_KEY = "active_branch_id"


def can_switch(request: HttpRequest) -> bool:
    """Staff not bound to a branch, in a company with more than one."""
    user = request.user
    return (
        getattr(request, "branch", None) is not None
        and user.is_authenticated
        and getattr(user, "branch_id", None) is None
    )


def company_branches(request: HttpRequest) -> list[Branch]:
    branch = getattr(request, "branch", None)
    if branch is None:
        return []
    return list(Branch.objects.filter(tenant_id=branch.tenant_id, is_active=True))


def branch_context(request: HttpRequest) -> dict[str, Any]:
    branches = company_branches(request) if can_switch(request) else []
    return {
        "active_branch": getattr(request, "branch", None),
        "branch_choices": branches if len(branches) > 1 else [],
    }


def _safe_next(request: HttpRequest) -> str:
    target = request.POST.get("next") or "/pos/"
    return target if target.startswith("/") and not target.startswith("//") else "/"


@login_required
@require_POST
def switch_branch(request: HttpRequest) -> HttpResponse:
    if not can_switch(request):
        return redirect(_safe_next(request))
    try:
        branch_id = uuid.UUID(request.POST.get("branch", ""))
    except ValueError:
        branch_id = None
    branch = (
        Branch.objects.filter(
            pk=branch_id,
            tenant_id=request.branch.tenant_id,  # type: ignore[attr-defined]
            is_active=True,
        ).first()
        if branch_id
        else None
    )
    if branch is None:
        messages.error(request, "Sucursal no disponible")
    else:
        request.session[SESSION_KEY] = str(branch.pk)
        log_audit(request, "branch.switch", branch.name)
    return redirect(_safe_next(request))


def branch_report(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Let company-wide staff read a report for one branch or all (``?sucursal=``).

    Staff bound to a branch always get their own. ``request.report_scope`` is the
    chosen slug, ``"todas"`` for the consolidated view, or ``""`` for the active
    branch; the template uses it to keep the choice in links and exports.
    """

    @functools.wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        choice = request.GET.get("sucursal", "")
        scope: Any = getattr(request, "branch", None)
        request.report_scope = ""  # type: ignore[attr-defined]
        if choice and can_switch(request):
            if choice == ALL:
                scope = None
                request.report_scope = ALL  # type: ignore[attr-defined]
            else:
                chosen = Branch.objects.filter(
                    tenant_id=request.branch.tenant_id,  # type: ignore[attr-defined]
                    slug=choice,
                    is_active=True,
                ).first()
                if chosen is not None:
                    scope = chosen
                    request.report_scope = choice  # type: ignore[attr-defined]
        with branch_scope(scope):
            return view(request, *args, **kwargs)

    return wrapper
