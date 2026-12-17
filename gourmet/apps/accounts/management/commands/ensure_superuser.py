from __future__ import annotations

import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from gourmet.config import config

DEV_DEFAULT_PASSWORD = "admin"


class Command(BaseCommand):
    help = "Creates or updates a platform superuser from environment variables"

    def handle(self, *args, **options):
        User = get_user_model()
        production = config.DJANGO_ENV == "production"
        email = os.environ.get("SUPERUSER_EMAIL", "admin@example.com")
        name = os.environ.get("SUPERUSER_NAME", "Admin")
        password = os.environ.get("SUPERUSER_PASSWORD", "")

        if production:
            if not password:
                self.stdout.write("SUPERUSER_PASSWORD not set: skipping superuser.")
                return
            try:
                validate_password(password)
            except ValidationError as exc:
                raise CommandError(
                    "SUPERUSER_PASSWORD is too weak: " + " ".join(exc.messages)
                ) from exc
        elif not password:
            password = DEV_DEFAULT_PASSWORD

        user = User.objects.filter(email=email).first()
        if user is None:
            User.objects.create_superuser(
                email=email, password=password, name=name, tenant=None
            )
            self.stdout.write(self.style.SUCCESS(f"Superuser created: {email}"))
            return

        user.is_staff = True
        user.is_superuser = True
        user.name = name
        user.tenant = None
        # In production an existing password is only rotated on purpose.
        if not production or os.environ.get("SUPERUSER_RESET_PASSWORD") == "1":
            user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"Superuser updated: {email}"))
