from __future__ import annotations

from uuid import UUID

from ninja import Schema


class RegisterIn(Schema):
    email: str
    name: str
    number: str = ""
    password: str
    role_id: UUID | None = None


class LoginIn(Schema):
    email: str
    password: str
    otp: str = ""  # authenticator or recovery code; required for superusers


class RoleOut(Schema):
    id: UUID
    name: str
    description: str | None = None
    model_config = {"from_attributes": True}


class RoleIn(Schema):
    name: str
    description: str | None = None


class TenantOut(Schema):
    id: UUID
    name: str
    slug: str
    domain: str = ""
    is_active: bool
    business_name: str = ""
    business_nit: str = ""
    auto_close_minutes: int = 30
    model_config = {"from_attributes": True}


class TenantIn(Schema):
    name: str
    slug: str
    domain: str = ""
    is_active: bool = True
    business_name: str = ""
    business_nit: str = ""
    auto_close_minutes: int = 30


class TenantModuleOut(Schema):
    module: str
    enabled: bool


class UserOut(Schema):
    id: UUID
    email: str
    name: str
    number: str
    role: RoleOut | None = None
    tenant: TenantOut | None = None
    is_staff: bool
    is_active: bool
    is_superuser: bool = False
    model_config = {"from_attributes": True}


class AuthTokenOut(Schema):
    token: str
    user: UserOut


class UserIn(Schema):
    email: str
    name: str
    number: str = ""
    role_id: UUID | None = None
    is_staff: bool = False
    is_active: bool = True
    password: str | None = None
