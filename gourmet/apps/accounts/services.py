from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib.auth import authenticate
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404

from .forms import CustomUserCreationForm
from .models import AuthToken, Role, Tenant, TenantModule, User
from .schemas import RegisterIn, RoleIn, UserIn
from .tenancy import ensure_tenant_modules


class UserService:
    @staticmethod
    def register(data: RegisterIn, tenant: Tenant | None = None) -> tuple[User, AuthToken]:
        form_data: dict[str, Any] = {
            "email": data.email,
            "name": data.name,
            "number": data.number,
            "password1": data.password,
            "password2": data.password,
        }
        if data.role_id:
            role = Role.objects.filter(pk=data.role_id).first()
            if tenant and role and role.tenant_id != tenant.id:
                raise ValueError("Role no pertenece al tenant")
            form_data["role"] = data.role_id
        form = CustomUserCreationForm(form_data)
        if not form.is_valid():
            errors = "; ".join(
                f"{k}: {', '.join(str(e) for e in v)}"
                for k, v in form.errors.items()
            )
            raise ValueError(errors)
        user = form.save(commit=False)
        if tenant is not None:
            user.tenant = tenant
        user.save()
        token = AuthToken.create_token(user)
        return user, token

    @staticmethod
    def login(email: str, password: str) -> User | None:
        return authenticate(email=email, password=password)

    @staticmethod
    def list(tenant: Tenant | None = None) -> QuerySet[User]:
        qs = User.objects.select_related("role", "tenant").all().order_by("email")
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        return qs

    @staticmethod
    def get(user_id: UUID, tenant: Tenant | None = None) -> User:
        qs = User.objects.select_related("role", "tenant")
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        return get_object_or_404(qs, pk=user_id)

    @staticmethod
    def update(user: User, data: UserIn) -> User:
        user.email = data.email
        user.name = data.name
        user.number = data.number
        user.role_id = data.role_id
        user.is_staff = data.is_staff
        user.is_active = data.is_active
        if data.password:
            user.set_password(data.password)
        user.save()
        return user


class RoleService:
    @staticmethod
    def list(tenant: Tenant | None = None) -> QuerySet[Role]:
        qs = Role.objects.select_related("tenant").all().order_by("name")
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        return qs

    @staticmethod
    def create(data: RoleIn, tenant: Tenant | None = None) -> Role:
        if Role.objects.filter(name=data.name, tenant=tenant).exists():
            raise ValueError("Role with this name already exists")
        return Role.objects.create(
            name=data.name, description=data.description, tenant=tenant
        )

    @staticmethod
    def get(role_id: UUID, tenant: Tenant | None = None) -> Role:
        qs = Role.objects.select_related("tenant")
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        return get_object_or_404(qs, pk=role_id)

    @staticmethod
    def update(role: Role, data: RoleIn) -> Role:
        if (
            data.name != role.name
            and Role.objects.filter(name=data.name, tenant=role.tenant).exists()
        ):
            raise ValueError("Role with this name already exists")
        role.name = data.name
        role.description = data.description
        role.save()
        return role

    @staticmethod
    def delete(role: Role) -> None:
        role.delete()


class TenantService:
    @staticmethod
    def list() -> QuerySet[Tenant]:
        return Tenant.objects.all().order_by("name")

    @staticmethod
    def create(name: str, slug: str) -> Tenant:
        tenant = Tenant.objects.create(name=name, slug=slug)
        ensure_tenant_modules(tenant)
        return tenant

    @staticmethod
    def get(tenant_id: UUID) -> Tenant:
        return get_object_or_404(Tenant, pk=tenant_id)

    @staticmethod
    def set_module(tenant: Tenant, module: str, enabled: bool) -> TenantModule:
        obj, _ = TenantModule.objects.get_or_create(
            tenant=tenant, module=module, defaults={"enabled": enabled}
        )
        obj.enabled = enabled
        obj.save(update_fields=["enabled"])
        return obj
