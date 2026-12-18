from __future__ import annotations

import uuid


class RequestIDMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request_id = str(uuid.uuid4())
        request.request_id = request_id
        response = self.get_response(request)
        response["X-Request-ID"] = request_id
        return response


class TenantMiddleware:
    """Resolve tenant from domain, session/superadmin selection, or user."""

    SESSION_KEY = "active_tenant_id"

    def __init__(self, get_response):
        self.get_response = get_response

    def _resolve_by_host(self, Tenant, request):
        host = request.get_host().split(":")[0].lower()
        if not host:
            return None
        tenant = Tenant.objects.filter(is_active=True, domain__iexact=host).first()
        if tenant:
            return tenant
        slug = host.split(".")[0]
        return Tenant.objects.filter(is_active=True, slug=slug).first()

    def __call__(self, request):
        request.tenant = None
        user = getattr(request, "user", None)
        from gourmet.apps.accounts.models import Tenant

        host_tenant = self._resolve_by_host(Tenant, request)
        request.tenant = host_tenant

        if user is not None and user.is_authenticated:
            if user.is_superuser:
                slug = request.headers.get("X-Tenant-Slug") or request.GET.get("tenant")
                tenant_id = request.session.get(self.SESSION_KEY)
                qs = Tenant.objects.filter(is_active=True)
                if slug:
                    t = qs.filter(slug=slug).first()
                    if t:
                        request.tenant = t
                        request.session[self.SESSION_KEY] = str(t.id)
                elif tenant_id:
                    t = qs.filter(id=tenant_id).first()
                    if t:
                        request.tenant = t
            else:
                request.tenant = getattr(user, "tenant", None) or host_tenant
        return self.get_response(request)


class BranchMiddleware:
    """Pick the request's branch and scope branch-owned queries to it.

    Staff bound to a branch always work there. Staff with every branch (owner,
    admin) work on the one chosen in the switcher, else the first. Superusers
    and anonymous visitors stay unscoped (see ``accounts/branches.py``).
    """

    SESSION_KEY = "active_branch_id"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from gourmet.apps.accounts.branches import branch_scope

        request.branch = self._resolve(request)
        with branch_scope(request.branch):
            return self.get_response(request)

    def _resolve(self, request):
        from gourmet.apps.accounts.models import Branch

        user = getattr(request, "user", None)
        tenant = getattr(request, "tenant", None)
        if user is None or not user.is_authenticated or user.is_superuser:
            return None
        if tenant is None or user.tenant_id != tenant.pk:
            return None
        if user.branch_id is not None:
            return user.branch
        chosen = request.session.get(self.SESSION_KEY)
        if chosen:
            branch = Branch.objects.filter(
                pk=chosen, tenant=tenant, is_active=True
            ).first()
            if branch is not None:
                return branch
        return Branch.default_for(tenant.pk)


class TenantObjectGuardMiddleware:
    """404 before any view runs if a URL kwarg names another tenant's object.

    Covers session users. API token users are checked in ``TokenAuth``.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        from gourmet.apps.accounts.tenancy import guard_tenant_kwargs

        user = getattr(request, "user", None)
        if view_kwargs and user is not None and user.is_authenticated:
            guard_tenant_kwargs(user, view_kwargs)
        return None
