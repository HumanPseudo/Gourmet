from __future__ import annotations

from django.core.management.base import CommandError

from gourmet.config import config


def refuse_in_production() -> None:
    """Demo seeds wipe data and create users with known passwords."""
    if config.DJANGO_ENV == "production":
        raise CommandError("Seed commands are disabled when DJANGO_ENV=production.")
