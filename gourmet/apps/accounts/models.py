from __future__ import annotations

import hashlib
import secrets
import uuid
from typing import Any, TypeVar

from django.contrib.auth.models import AbstractUser, UserManager
from django.core.files.storage import storages
from django.core.validators import RegexValidator
from django.db import models

_T = TypeVar("_T", bound="User")


def _brand_storage():
    """Same bucket as menu images (local disk or S3)."""
    return storages["menu_images"]


def tenant_media_prefix(tenant: Tenant | None) -> str:
    """Folder every uploaded file of a tenant lives under.

    Keeps each restaurant's files apart in the bucket, so a tenant's files can
    be listed, moved or deleted on their own. Rows without a tenant (legacy
    single-tenant data) go to ``shared/``.
    """
    return f"tenants/{tenant.slug}" if tenant is not None else "shared"


def tenant_logo_upload_to(instance: Tenant, filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "png"
    return f"{tenant_media_prefix(instance)}/logo-{uuid.uuid4().hex[:8]}.{ext}"


def tenant_transfer_qr_upload_to(instance: Tenant, filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "png"
    return f"{tenant_media_prefix(instance)}/transfer-qr-{uuid.uuid4().hex[:8]}.{ext}"


# Closed list: the chosen pair builds a Google Fonts URL and CSS variables, so
# no tenant-provided text ever reaches a <link> or <style>.
FONT_PAIRS: dict[str, tuple[str, str, str]] = {
    # key: (label, display family, body family)
    "clasica": ("Clásica", "Cormorant Garamond", "Noto Sans KR"),
    "moderna": ("Moderna", "Playfair Display", "Inter"),
    "geometrica": ("Geométrica", "Montserrat", "Montserrat"),
    "amable": ("Amable", "Poppins", "Nunito"),
    "neutra": ("Neutra", "Inter", "Inter"),
}


def _validate_logo(value) -> None:
    from gourmet.apps.menu.models import validate_image_extension, validate_image_size

    validate_image_extension(value)
    validate_image_size(value)


class Tenant(models.Model):
    """A tenant/company in the multi-tenant system."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    name: models.CharField[str, str] = models.CharField(max_length=150)
    slug: models.SlugField[str, str] = models.SlugField(max_length=80, unique=True)
    domain: models.CharField[str, str] = models.CharField(
        max_length=255, blank=True, default="", db_index=True
    )
    is_active: models.BooleanField[bool, bool] = models.BooleanField(default=True)
    business_name: models.CharField[str, str] = models.CharField(
        max_length=150, blank=True, default=""
    )
    business_nit: models.CharField[str, str] = models.CharField(
        max_length=50, blank=True, default=""
    )
    auto_close_minutes: models.PositiveIntegerField[int, int] = (
        models.PositiveIntegerField(default=30)
    )
    logo: models.ImageField = models.ImageField(
        upload_to=tenant_logo_upload_to,
        storage=_brand_storage,
        validators=[_validate_logo],
        blank=True,
        null=True,
    )
    loyalty_points_per_1000: models.PositiveIntegerField[int | None, int | None] = (
        models.PositiveIntegerField(
            null=True, blank=True, help_text="Vacío = valor global"
        )
    )
    loyalty_point_value: models.PositiveIntegerField[int | None, int | None] = (
        models.PositiveIntegerField(
            null=True, blank=True, help_text="Vacío = valor global"
        )
    )
    accent_color: models.CharField[str, str] = models.CharField(
        max_length=7,
        blank=True,
        default="",
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$", "Usa un color hex #RRGGBB")],
    )
    font_pair: models.CharField[str, str] = models.CharField(
        max_length=20,
        choices=[(k, v[0]) for k, v in FONT_PAIRS.items()],
        default="clasica",
    )
    transfer_qr: models.ImageField = models.ImageField(
        upload_to=tenant_transfer_qr_upload_to,
        storage=_brand_storage,
        validators=[_validate_logo],
        blank=True,
        null=True,
        help_text="QR del banco (Bancolombia, Nequi, Bre-B) para transferencias",
    )
    transfer_info: models.CharField[str, str] = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Banco, tipo y número de cuenta o llave, titular",
    )
    order_link_enabled: models.BooleanField[bool, bool] = models.BooleanField(
        default=False, help_text="Recibir pedidos por el link público /pedir/<slug>/"
    )
    order_link_delivery: models.BooleanField[bool, bool] = models.BooleanField(
        default=False, help_text="El link ofrece domicilio además de recoger"
    )

    class TaxRegime(models.TextChoices):
        GLOBAL = "", "Según configuración del servidor (TAX_RESPONSIBLE)"
        NONE = "none", "No responsable: sin INC ni IVA (< 3.500 UVT)"
        INC = "inc", "INC 8%: restaurante con servicio a la mesa"
        IVA = "iva", "IVA 19%: comida rápida, franquicia, para llevar"

    tax_regime: models.CharField[str, str] = models.CharField(
        max_length=4,
        choices=TaxRegime.choices,
        blank=True,
        default="",
        help_text="Lo edita solo el superadmin; aplica a los ítems nuevos",
    )
    queue_token: models.CharField[str, str] = models.CharField(
        max_length=32,
        blank=True,
        default="",
        db_index=True,
        help_text="Secreto de la URL de la pantalla pública de cola (vacío = apagada)",
    )
    whatsapp_phone: models.CharField[str, str] = models.CharField(
        max_length=20,
        blank=True,
        default="",
        help_text="WhatsApp del negocio, con indicativo (573001234567)",
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)
    updated_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Branch(models.Model):
    """A location (sucursal) of a company. Every company has at least one."""

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant: models.ForeignKey[Tenant, Tenant] = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="branches"
    )
    tenant_id: uuid.UUID
    name: models.CharField[str, str] = models.CharField(max_length=80)
    slug: models.SlugField[str, str] = models.SlugField(
        max_length=80, help_text="Identifica la sucursal en links públicos"
    )
    address: models.CharField[str, str] = models.CharField(
        max_length=200, blank=True, default=""
    )
    phone: models.CharField[str, str] = models.CharField(
        max_length=20, blank=True, default=""
    )
    is_active: models.BooleanField[bool, bool] = models.BooleanField(default=True)
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    DEFAULT_NAME = "Principal"

    class Meta:
        ordering = ["created_at", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="accounts_branch_tenant_slug_uniq"
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @classmethod
    def default_for(cls, tenant_id: Any) -> Branch:
        """The company's first active branch, created if it has none."""
        branch = cls.objects.filter(tenant_id=tenant_id, is_active=True).first()
        if branch is None:
            branch, _ = cls.objects.get_or_create(
                tenant_id=tenant_id,
                slug="principal",
                defaults={"name": cls.DEFAULT_NAME},
            )
        return branch


class Role(models.Model):
    """
    Model representing user roles (e.g., Admin, Manager, Customer).
    """

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant: models.ForeignKey[Tenant | None, Tenant | None] = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="roles",
    )
    name: models.CharField[str, str] = models.CharField(max_length=100)
    description: models.TextField[str | None, str | None] = models.TextField(
        blank=True, null=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"],
                name="accounts_role_tenant_name_uniq",
            )
        ]
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class CustomUserManager(UserManager[_T]):
    """
    Custom manager for User model where email is the unique identifier
    for authentication instead of usernames.
    """

    def create_user(
        self,
        username: str | None = None,
        email: str | None = None,
        password: str | None = None,
        **extra_fields: Any,
    ) -> _T:
        if not email:
            raise ValueError("The Email field must be set")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(
        self,
        username: str | None = None,
        email: str | None = None,
        password: str | None = None,
        **extra_fields: Any,
    ) -> _T:
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("tenant", None)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(email=email, password=password, **extra_fields)


class User(AbstractUser):
    """
    Custom user model for the gourmet project using Email as the primary identifier.
    """

    username = None  # type: ignore[assignment]

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant: models.ForeignKey[Tenant | None, Tenant | None] = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="users",
    )
    tenant_id: uuid.UUID | None
    email: models.EmailField[str, str] = models.EmailField(
        unique=True, verbose_name="Email Address"
    )
    name: models.CharField[str, str] = models.CharField(
        max_length=255, blank=True, verbose_name="Full Name"
    )
    number: models.CharField[str, str] = models.CharField(
        max_length=20, blank=True, verbose_name="Phone Number"
    )
    role: models.ForeignKey[Role | None, Role | None] = models.ForeignKey(
        Role,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="users",
    )
    role_id: uuid.UUID | None
    branch: models.ForeignKey[Branch | None, Branch | None] = models.ForeignKey(
        Branch,
        # Never fall back to "all branches" because a branch disappeared.
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="users",
        help_text="Vacío = todas las sucursales de la empresa",
    )
    branch_id: uuid.UUID | None
    is_staff: bool
    is_active: bool

    # Disable default first_name and last_name in favor of 'name'
    first_name = None  # type: ignore[assignment]
    last_name = None  # type: ignore[assignment]

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = CustomUserManager()  # type: ignore[misc]

    def __str__(self) -> str:
        return self.email

    def _has_role(self, name: str) -> bool:
        return self.is_staff and self.role is not None and self.role.name == name

    @property
    def is_platform_superadmin(self) -> bool:
        """Global superadmin with access to all tenants and Django admin."""
        return self.is_superuser

    @property
    def is_tenant_admin(self) -> bool:
        """Tenant-scoped admin; no Django admin/platform access."""
        return self.is_staff and not self.is_superuser and self._has_role("admin")

    @property
    def is_admin(self) -> bool:
        """Administrative access. Superusers always qualify (mirrors
        ``role_required``'s superuser bypass)."""
        return self.is_superuser or self._has_role("admin")

    @property
    def is_waiter(self) -> bool:
        """True for staff users whose role is ``waiter``."""
        return self._has_role("waiter")

    @property
    def is_kitchen(self) -> bool:
        """True for staff users whose role is ``kitchen``."""
        return self._has_role("kitchen")


class AuditLog(models.Model):
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=50)
    target = models.CharField(max_length=200, blank=True)
    detail = models.CharField(max_length=500, blank=True)
    ip = models.GenericIPAddressField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.user} {self.action}"


class TenantModule(models.Model):
    """Feature/module toggle per tenant, managed by platform superadmin."""

    MODULE_REGISTRY: list[tuple[str, str]] = [
        ("pos", "POS"),
        ("kitchen", "Cocina/KDS"),
        ("orders", "Órdenes"),
        ("tables", "Mesas/Piso"),
        ("reservations", "Reservas"),
        ("inventory", "Inventario"),
        ("reports", "Reportes/Dashboard"),
        ("qr_menu", "Menú QR"),
        ("jukebox", "Jukebox"),
    ]

    id: models.UUIDField[uuid.UUID, uuid.UUID] = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    tenant: models.ForeignKey[Tenant, Tenant] = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="modules"
    )
    module: models.CharField[str, str] = models.CharField(max_length=32)
    enabled: models.BooleanField[bool, bool] = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "module"],
                name="accounts_tenant_module_uniq",
            )
        ]
        ordering = ["module"]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.module}:{self.enabled}"

    @classmethod
    def module_keys(cls) -> list[str]:
        return [key for key, _ in cls.MODULE_REGISTRY]


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class AuthToken(models.Model):
    """API token. Only the SHA-256 of the token is stored; the plain value is
    returned once, at login, as ``plaintext`` on the created instance."""

    key: models.CharField[str, str] = models.CharField(max_length=64, primary_key=True)
    user: models.ForeignKey[User, User] = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="auth_tokens"
    )
    created: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    plaintext: str = ""

    def __str__(self) -> str:
        return self.key[:12] + "…"

    @classmethod
    def generate_key(cls) -> str:
        return secrets.token_hex(32)

    @classmethod
    def create_token(cls, user: User) -> AuthToken:
        raw = cls.generate_key()
        token = cls.objects.create(key=hash_token(raw), user=user)
        token.plaintext = raw
        return token

    @classmethod
    def lookup(cls, raw: str):
        return cls.objects.filter(key=hash_token(raw))


class MFADevice(models.Model):
    """Authenticator app (TOTP) of a platform superuser."""

    user: models.OneToOneField[User, User] = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="mfa_device"
    )
    secret: models.CharField[str, str] = models.CharField(max_length=64)
    confirmed_at: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )
    last_step: models.BigIntegerField[int, int] = models.BigIntegerField(
        default=-1, help_text="Last accepted TOTP step (a code works only once)"
    )
    created_at: models.DateTimeField[Any, Any] = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"MFA {self.user}"


class MFARecoveryCode(models.Model):
    """Single-use backup code; only its SHA-256 is stored."""

    user: models.ForeignKey[User, User] = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="mfa_recovery_codes"
    )
    code_hash: models.CharField[str, str] = models.CharField(max_length=64)
    used_at: models.DateTimeField[Any, Any] = models.DateTimeField(
        null=True, blank=True
    )

    def __str__(self) -> str:
        return f"Recovery code of {self.user} ({'used' if self.used_at else 'unused'})"
