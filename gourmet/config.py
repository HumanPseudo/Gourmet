import base64
import os
from pathlib import Path
from typing import Literal

from goodconf import Field, GoodConf

PROJECT_DIR = Path(__file__).parents[1].resolve()


class Config(GoodConf):
    """Configuration for gourmet."""

    DEBUG: bool = False
    ALLOWED_HOSTS: list[str] = Field(
        default=["*"],
        description="Hosts allowed to serve the site "
        "https://docs.djangoproject.com/en/6.0/ref/settings/#allowed-hosts",
    )
    DATABASE_URL: str = Field(
        default="sqlite:///./sqlite3.db",
        description="A string with the database URL as defined in "
        "https://github.com/jazzband/dj-database-url#url-schema",
    )
    DJANGO_ENV: Literal["development", "dev", "production"] = Field(
        default="production",
        description="Toggle deployment settings for local development or production",
    )
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        description="Python logging level",
    )
    SECRET_KEY: str = Field(
        initial=lambda: base64.b64encode(os.urandom(60)).decode(),
        description="A long random string you keep secret "
        "https://docs.djangoproject.com/en/6.0/ref/settings/#secret-key",
    )
    ENVIRONMENT: str = Field(
        "development",
        description="Name of deployed environment (e.g. 'staging', 'production')",
    )
    BASIC_AUTH_CREDENTIALS: str = Field(
        default="",
        description=(
            "Basic Auth credentials for the site in the format 'username:password'"
        ),
    )
    SENTRY_DSN: str = Field(
        default="",
        description="Sentry DSN to enable error logging",
    )
    SENTRY_TRACES_SAMPLE_RATE: float = Field(
        default=0.25,
        description="Sentry trace sample rate "
        "https://docs.sentry.io/product/sentry-basics/concepts/tracing/trace-view/",
    )
    TEMPLATE_DEBUG: bool = Field(
        default=DEBUG,
        description="Enable to measure template coverage",
    )
    CORS_ALLOWED_ORIGINS: list[str] = Field(
        default=["http://localhost:5173"],
        description="Allowed origins for CORS (e.g. frontend dev server)",
    )
    CSRF_TRUSTED_ORIGINS: list[str] = Field(
        default=[],
        description="Trusted origins for CSRF (e.g. https://example.com)",
    )
    ADMIN_EMAIL: str = Field(
        default="",
        description="Email address for server error notifications",
    )
    EMAIL_HOST: str = Field(
        default="localhost",
        description="SMTP host for sending emails",
    )
    EMAIL_PORT: int = Field(
        default=25,
        description="SMTP port for sending emails",
    )
    EMAIL_HOST_USER: str = Field(
        default="",
        description="SMTP user for sending emails",
    )
    EMAIL_HOST_PASSWORD: str = Field(
        default="",
        description="SMTP password for sending emails",
    )
    EMAIL_USE_TLS: bool = Field(
        default=False,
        description="Enable TLS for SMTP",
    )
    EMAIL_USE_SSL: bool = Field(
        default=False,
        description="Enable SSL for SMTP",
    )
    DEFAULT_FROM_EMAIL: str = Field(
        default="webmaster@localhost",
        description="Default from address for emails",
    )
    SERVER_EMAIL: str = Field(
        default="root@localhost",
        description="Email address for system-generated error messages",
    )
    PEAR_API_URL: str = Field(
        default="http://localhost:9863/api/v1",
        description="URL for the Pear (Music Player Desktop) API",
    )
    TIME_ZONE: str = Field(
        default="America/Bogota",
        description="Local time zone for daily close, reports and reservations",
    )
    TRUSTED_PROXY_HOPS: int = Field(
        default=0,
        description=(
            "Reverse proxies in front of the app that append X-Forwarded-For. "
            "0 uses REMOTE_ADDR as the client IP."
        ),
    )
    PAYROLL_WEEKLY_HOURS: int = Field(
        default=42,
        description="Weekly hours before overtime (Ley 2101: 42 from July 2026)",
    )
    PAYROLL_OVERTIME_MULTIPLIER: float = Field(
        default=1.25,
        description="Overtime pay multiplier (daytime overtime is +25%)",
    )
    PAYROLL_LABOR_LOAD: float = Field(
        default=1.52,
        description="Employer cost over base pay for dish labor cost "
        "(health, pension, ARL, parafiscales, prestaciones ~52% in Colombia)",
    )
    LOYALTY_POINTS_PER_1000: int = Field(
        default=1,
        description="Loyalty points earned per $1.000 spent (0 disables earning)",
    )
    LOYALTY_POINT_VALUE: int = Field(
        default=10,
        description="Discount in pesos for each redeemed loyalty point",
    )
    BUSINESS_NAME: str = Field(
        default="Gourmet",
        description="Business name shown on receipts",
    )
    BUSINESS_NIT: str = Field(
        default="123.456.789-0",
        description="Business NIT shown on receipts",
    )
    API_TOKEN_TTL_HOURS: int = Field(
        default=720,
        description="API bearer tokens expire this many hours after login.",
    )
    MFA_SUPERUSER: bool | None = Field(
        default=None,
        description=(
            "Require an authenticator-app code (TOTP) from platform superusers. "
            "Empty = on in production, off in development."
        ),
    )
    REDIS_URL: str = Field(
        default="",
        description=(
            "Shared cache for gunicorn workers (login lockout, PIN failures, API "
            "throttling), e.g. redis://redis:6379/0 or rediss://:pass@host:6380/0. "
            "Empty = per-process memory cache (fine for one worker or local dev). "
            "If Redis goes down the app degrades to per-process counting and logs."
        ),
    )
    TAX_RESPONSIBLE: bool = Field(
        default=True,
        description=(
            "Whether the business charges INC/IVA. Set to false for small "
            "restaurants (< 3.500 UVT) that are not responsible for INC or IVA: "
            "new order items then snapshot a 0% tax rate. Only the default: a "
            "tenant's tax_regime (set by the superadmin) overrides it."
        ),
    )

    # Menu Images Storage (Supabase S3-compatible)
    MENU_IMAGE_BASE_URL: str = Field(
        default="/media/menu/",
        description=(
            "Base URL for menu images. In dev: /media/menu/. "
            "In prod: https://<project>.supabase.co/storage/v1/object/public/<bucket>/"
        ),
    )
    SUPABASE_STORAGE_ENDPOINT: str = Field(
        default="",
        description=(
            "Supabase S3-compatible endpoint, e.g. "
            "https://jnximziycwmcauyfilmy.supabase.co/storage/v1/s3"
        ),
    )
    SUPABASE_STORAGE_REGION: str = Field(
        default="",
        description="Region for Supabase S3 storage (e.g. us-east-1)",
    )
    SUPABASE_STORAGE_ACCESS_KEY: str = Field(
        default="",
        description="Supabase S3 access key",
    )
    SUPABASE_STORAGE_SECRET_KEY: str = Field(
        default="",
        description="Supabase S3 secret key",
    )
    SUPABASE_STORAGE_BUCKET: str = Field(
        default="Gourmet",
        description="Bucket name for menu images in Supabase",
    )
    SUPABASE_STORAGE_PUBLIC_URL: str = Field(
        default="",
        description=(
            "Public base URL for served images, e.g. "
            "https://jnximziycwmcauyfilmy.supabase.co/storage/v1/object/public/menu-images/"
        ),
    )

    # POS Settings
    AUTO_CLOSE_MINUTES: int = Field(
        default=30,
        description=(
            "Minutos tras pago y todo servido para cerrar la mesa automáticamente"
        ),
    )

    model_config = {"default_files": ["gourmet.yml"]}


config = Config()
