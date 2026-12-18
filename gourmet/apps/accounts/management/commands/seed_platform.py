from __future__ import annotations

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from gourmet.apps.accounts.management.demo_guard import refuse_in_production
from gourmet.apps.accounts.models import Role, Tenant
from gourmet.apps.accounts.tenancy import ensure_tenant_modules


class Command(BaseCommand):
    help = "Seed platform superadmin, demo tenant and tenant admin"

    def handle(self, *args, **options):
        refuse_in_production()
        User = get_user_model()
        sa_email = os.environ.get("SUPERUSER_EMAIL", "admin@example.com")
        sa_password = os.environ.get("SUPERUSER_PASSWORD", "admin")
        sa_name = os.environ.get("SUPERUSER_NAME", "Platform Superadmin")

        sa, created = User.objects.get_or_create(
            email=sa_email,
            defaults={"name": sa_name, "is_staff": True, "is_superuser": True},
        )
        sa.name = sa_name
        sa.is_staff = True
        sa.is_superuser = True
        sa.tenant = None
        sa.set_password(sa_password)
        sa.save()
        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if created else 'Updated'} platform superadmin: {sa_email}"
            )
        )

        tenant, _ = Tenant.objects.get_or_create(
            slug="demo", defaults={"name": "Demo Tenant"}
        )
        ensure_tenant_modules(tenant)
        self.stdout.write(self.style.SUCCESS(f"Tenant ready: {tenant.slug}"))

        admin_role, _ = Role.objects.get_or_create(
            tenant=tenant, name="admin", defaults={"description": "Tenant admin"}
        )
        ta_email = os.environ.get("TENANT_ADMIN_EMAIL", "tenant-admin@example.com")
        ta_password = os.environ.get("TENANT_ADMIN_PASSWORD", "tenant1234")
        ta, created = User.objects.get_or_create(
            email=ta_email,
            defaults={
                "name": "Tenant Admin",
                "tenant": tenant,
                "role": admin_role,
                "is_staff": True,
            },
        )
        ta.name = "Tenant Admin"
        ta.tenant = tenant
        ta.role = admin_role
        ta.is_staff = True
        ta.is_superuser = False
        ta.set_password(ta_password)
        ta.save()
        self.stdout.write(
            self.style.SUCCESS(
                f"{'Created' if created else 'Updated'} tenant admin: {ta_email}"
            )
        )
