from __future__ import annotations

from typing import Any
from uuid import UUID

from django.http import HttpRequest
from ninja import NinjaAPI, Router
from ninja.pagination import paginate
from ninja.throttling import AnonRateThrottle, AuthRateThrottle
from ninja.types import DictStrAny

from gourmet.apps.accounts import lockout
from gourmet.apps.accounts.tenancy import current_tenant
from gourmet.apps.exceptions import register_exception_handlers
from gourmet.apps.inventory.api import router as inventory_router
from gourmet.apps.jukebox.api import router as jukebox_router
from gourmet.apps.menu.api import router as menu_router
from gourmet.apps.orders.api import router as orders_router
from gourmet.apps.schemas import MessageOut
from gourmet.apps.tables.api import router as tables_router

from .auth import AdminTokenAuth, PlatformSuperAdminAuth, TokenAuth
from .mfa_views import check_code, confirmed_device, mfa_required
from .models import AuthToken, Role, User
from .schemas import (
    AuthTokenOut,
    LoginIn,
    RegisterIn,
    RoleIn,
    RoleOut,
    TenantModuleOut,
    TenantOut,
    UserOut,
)
from .services import RoleService, TenantService, UserService
from .tenancy import MODULE_REGISTRY, ensure_tenant_modules

api = NinjaAPI(
    auth=TokenAuth(),
    title="Gourmet API",
    version="1.0.0",
    description="Restaurant management system — menu, orders, and administration.",
    throttle=[AnonRateThrottle(), AuthRateThrottle()],
)
admin_api = Router(auth=AdminTokenAuth())
platform_api = Router(auth=PlatformSuperAdminAuth())

register_exception_handlers(api)


# Public endpoints


@api.post(
    "/auth/register",
    auth=None,
    tags=["Auth"],
    response={201: AuthTokenOut, 400: MessageOut},
    summary="Register a new user",
)
def register(
    request: HttpRequest, payload: RegisterIn
) -> tuple[int, AuthTokenOut | dict[str, str]]:
    try:
        user, token = UserService.register(
            payload, tenant=getattr(request, "tenant", None)
        )
    except ValueError as e:
        return 400, {"detail": str(e)}
    return 201, AuthTokenOut(token=token.plaintext, user=UserOut.model_validate(user))


@api.post(
    "/auth/login",
    auth=None,
    tags=["Auth"],
    response={200: AuthTokenOut, 401: MessageOut, 403: MessageOut, 429: MessageOut},
    summary="Login and get auth token",
    description="Platform superusers with MFA on also send `otp`: the authenticator "
    "code or a recovery code.",
)
def login_view(
    request: HttpRequest, payload: LoginIn
) -> tuple[int, AuthTokenOut | dict[str, str]]:
    if lockout.is_locked(payload.email, request):
        return 429, {"detail": "Too many failed attempts, try again later"}
    user = UserService.login(email=payload.email, password=payload.password)
    if not isinstance(user, User):
        lockout.register_failure(payload.email, request)
        return 401, {"detail": "Invalid credentials"}
    lockout.reset(payload.email, request)
    if mfa_required(user):
        if confirmed_device(user) is None:
            return 403, {"detail": "Set up two-step verification on the web first"}
        if not check_code(user, payload.otp, request):
            return 401, {"detail": "Invalid or missing verification code"}
    token = AuthToken.create_token(user)
    return 200, AuthTokenOut(token=token.plaintext, user=UserOut.model_validate(user))


@api.post(
    "/auth/logout",
    tags=["Auth"],
    response=MessageOut,
    summary="Logout and invalidate token",
)
def logout_view(request: HttpRequest) -> dict[str, str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        key = auth_header.removeprefix("Bearer ")
        AuthToken.lookup(key).delete()
    return {"detail": "Logged out"}


@api.get(
    "/auth/me",
    tags=["Auth"],
    response={200: UserOut, 401: MessageOut},
    summary="Get current user profile",
)
def me(
    request: Any,
) -> tuple[int, UserOut] | tuple[int, DictStrAny]:
    if not request.auth:
        return 401, {"detail": "Not authenticated"}
    return 200, request.auth


# Admin endpoints


@admin_api.get("/roles", response=list[RoleOut], summary="List all roles")
@paginate
def list_roles(request: HttpRequest) -> Any:
    tenant = current_tenant(request)
    return RoleService.list(tenant=tenant)


@admin_api.post(
    "/roles",
    response={201: RoleOut, 400: MessageOut},
    summary="Create a role",
)
def create_role(
    request: HttpRequest, payload: RoleIn
) -> tuple[int, RoleOut] | tuple[int, dict[str, str]]:
    tenant = current_tenant(request)
    try:
        role = RoleService.create(payload, tenant=tenant)
    except ValueError as e:
        return 400, {"detail": str(e)}
    return 201, RoleOut.model_validate(role)


@admin_api.get("/roles/{role_id}", response=RoleOut, summary="Get role by ID")
def get_role(request: HttpRequest, role_id: UUID) -> Role:
    tenant = current_tenant(request)
    return RoleService.get(role_id, tenant=tenant)


@admin_api.put(
    "/roles/{role_id}",
    response={200: RoleOut, 400: MessageOut},
    summary="Update a role",
)
def update_role(
    request: HttpRequest, role_id: UUID, payload: RoleIn
) -> tuple[int, RoleOut | dict[str, str]]:
    tenant = current_tenant(request)
    role = RoleService.get(role_id, tenant=tenant)
    try:
        updated = RoleService.update(role, payload)
    except ValueError as e:
        return 400, {"detail": str(e)}
    return 200, RoleOut.model_validate(updated)


@admin_api.delete("/roles/{role_id}", response=MessageOut, summary="Delete a role")
def delete_role(request: HttpRequest, role_id: UUID) -> dict[str, str]:
    tenant = current_tenant(request)
    role = RoleService.get(role_id, tenant=tenant)
    RoleService.delete(role)
    return {"detail": "Role deleted"}


@admin_api.get("/users", response=list[UserOut], summary="List all users")
@paginate
def list_users(request: HttpRequest) -> Any:
    tenant = current_tenant(request)
    return UserService.list(tenant=tenant)


@admin_api.get("/users/{user_id}", response=UserOut, summary="Get user by ID")
def get_user(request: HttpRequest, user_id: UUID) -> User:
    tenant = current_tenant(request)
    return UserService.get(user_id, tenant=tenant)


# Platform superadmin endpoints


@platform_api.get("/tenants", response=list[TenantOut], summary="List tenants")
@paginate
def list_tenants(request: HttpRequest) -> Any:
    return TenantService.list()


@platform_api.get(
    "/tenants/{tenant_id}/modules",
    response=list[TenantModuleOut],
    summary="List tenant modules",
)
def list_tenant_modules(request: HttpRequest, tenant_id: UUID) -> Any:
    tenant = TenantService.get(tenant_id)
    ensure_tenant_modules(tenant)
    modules = tenant.modules.all().order_by("module")
    existing = {m.module: m.enabled for m in modules}
    return [
        TenantModuleOut(module=key, enabled=existing.get(key, True))
        for key, _ in MODULE_REGISTRY
    ]


@platform_api.post(
    "/tenants/{tenant_id}/modules/{module}",
    response=TenantModuleOut,
    summary="Toggle tenant module",
)
def toggle_tenant_module(request: HttpRequest, tenant_id: UUID, module: str) -> Any:
    if module not in {k for k, _ in MODULE_REGISTRY}:
        return api.create_response(request, {"detail": "Invalid module"}, status=400)
    tenant = TenantService.get(tenant_id)
    ensure_tenant_modules(tenant)
    current = tenant.modules.filter(module=module).first()
    enabled = not (current.enabled if current else True)
    obj = TenantService.set_module(tenant, module, enabled)
    return TenantModuleOut(module=obj.module, enabled=obj.enabled)


api.add_router("/admin", admin_api, tags=["Admin"])
api.add_router("/platform", platform_api, tags=["Platform"])
api.add_router("/menu", menu_router, tags=["Menu"])
api.add_router("/tables", tables_router, tags=["Tables"])
api.add_router("/jukebox", jukebox_router, tags=["Jukebox"])
api.add_router("/inventory", inventory_router, tags=["Inventory"])
api.add_router("/orders", orders_router, tags=["Orders"])
