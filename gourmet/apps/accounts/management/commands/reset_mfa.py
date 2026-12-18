"""Remove a user's authenticator so they enrol again at the next login."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from gourmet.apps.accounts.models import AuditLog, MFADevice, MFARecoveryCode, User


class Command(BaseCommand):
    help = "Reset two-step verification for a user (lost phone and recovery codes)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("email")

    def handle(self, *args: Any, **options: Any) -> None:
        user = User.objects.filter(email__iexact=options["email"]).first()
        if user is None:
            raise CommandError(f"No user with email {options['email']}")
        devices, _ = MFADevice.objects.filter(user=user).delete()
        MFARecoveryCode.objects.filter(user=user).delete()
        AuditLog.objects.create(
            action="mfa.reset", target=user.email, detail="manage.py"
        )
        if devices:
            self.stdout.write(
                f"MFA reset for {user.email}: enrols again at next login."
            )
        else:
            self.stdout.write(f"{user.email} had no authenticator.")
