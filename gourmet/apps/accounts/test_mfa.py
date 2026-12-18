from __future__ import annotations

import base64
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from . import mfa
from .models import AuditLog, AuthToken, MFADevice, MFARecoveryCode, Role, Tenant, User

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


class TotpTests(TestCase):
    def test_rfc6238_vector(self) -> None:
        # RFC 6238 appendix B, SHA-1, T=59 s, truncated to 6 digits.
        self.assertEqual(mfa.code_at(RFC_SECRET, 59 // 30), "287082")

    def test_drift_of_one_step_is_accepted(self) -> None:
        step = mfa.current_step()
        previous = mfa.code_at(RFC_SECRET, step - 1)
        self.assertEqual(mfa.match_step(RFC_SECRET, previous), step - 1)
        old = mfa.code_at(RFC_SECRET, step - 3)
        if old not in {mfa.code_at(RFC_SECRET, step + d) for d in (-1, 0, 1)}:
            self.assertIsNone(mfa.match_step(RFC_SECRET, old))

    def test_used_step_is_rejected(self) -> None:
        step = mfa.current_step()
        code = mfa.code_at(RFC_SECRET, step)
        self.assertIsNone(mfa.match_step(RFC_SECRET, code, last_step=step))

    def test_garbage_is_rejected(self) -> None:
        for code in ("", "abc", "1234567", "12 34"):
            self.assertIsNone(mfa.match_step(RFC_SECRET, code))

    def test_recovery_hash_ignores_format(self) -> None:
        code = mfa.new_recovery_codes()[0]
        self.assertEqual(
            mfa.hash_recovery(code), mfa.hash_recovery(code.replace("-", "").lower())
        )


@override_settings(MFA_SUPERUSER=True)
class SuperuserMFATests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.root = User.objects.create_superuser(
            email="root@gourmet.test", password="x12345678"
        )

    def _enrol(self) -> MFADevice:
        return MFADevice.objects.create(
            user=self.root, secret=RFC_SECRET, confirmed_at="2026-12-01T00:00Z"
        )

    def _code(self) -> str:
        return mfa.code_at(RFC_SECRET, mfa.current_step())

    def test_unenrolled_superuser_is_sent_to_setup(self) -> None:
        self.client.force_login(self.root)
        response = self.client.get("/accounts/platform/")
        self.assertRedirects(
            response,
            "/accounts/mfa/setup/?next=/accounts/platform/",
            target_status_code=200,
        )

    def test_admin_site_is_gated_too(self) -> None:
        self._enrol()
        self.client.force_login(self.root)
        response = self.client.get("/gourmet-admin/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/mfa/verify/"))

    @override_settings(MFA_SUPERUSER=False)
    def test_off_by_setting(self) -> None:
        self.client.force_login(self.root)
        self.assertEqual(self.client.get("/accounts/platform/").status_code, 200)

    def test_tenant_staff_are_not_affected(self) -> None:
        tenant = Tenant.objects.create(name="Casa", slug="casa")
        admin = User.objects.create_user(
            email="a@casa.test",
            password="x12345678",
            tenant=tenant,
            is_staff=True,
            role=Role.objects.get_or_create(tenant=tenant, name="admin")[0],
        )
        self.client.force_login(admin)
        self.assertEqual(self.client.get("/pos/").status_code, 200)

    def test_setup_flow(self) -> None:
        AuthToken.create_token(self.root)
        self.client.force_login(self.root)
        page = self.client.get(reverse("mfa_setup"))
        self.assertContains(page, "<svg")
        secret = self.client.session["mfa_pending_secret"]

        wrong = self.client.post(reverse("mfa_setup"), {"code": "000000"})
        self.assertContains(wrong, "no coincide")
        self.assertFalse(MFADevice.objects.exists())

        code = mfa.code_at(secret, mfa.current_step())
        done = self.client.post(
            reverse("mfa_setup"), {"code": code, "next": "/accounts/platform/"}
        )
        codes = done.context["codes"]
        self.assertEqual(len(codes), mfa.RECOVERY_CODES)
        device = MFADevice.objects.get(user=self.root)
        self.assertIsNotNone(device.confirmed_at)
        self.assertEqual(device.last_step, mfa.current_step())
        stored = set(MFARecoveryCode.objects.values_list("code_hash", flat=True))
        self.assertEqual(stored, {mfa.hash_recovery(c) for c in codes})
        self.assertFalse(AuthToken.objects.filter(user=self.root).exists())
        self.assertTrue(AuditLog.objects.filter(action="mfa.enrolled").exists())
        self.assertEqual(self.client.get("/accounts/platform/").status_code, 200)

    def test_enrolled_user_cannot_replace_device_without_code(self) -> None:
        self._enrol()
        self.client.force_login(self.root)
        self.assertRedirects(
            self.client.get(reverse("mfa_setup")),
            reverse("mfa_verify"),
            fetch_redirect_response=False,
        )

    def test_verify_with_totp_then_replay_fails(self) -> None:
        self._enrol()
        self.client.force_login(self.root)
        code = self._code()
        response = self.client.post(
            reverse("mfa_verify"), {"code": code, "next": "/accounts/platform/"}
        )
        self.assertRedirects(response, "/accounts/platform/")

        self.client.logout()
        self.client.force_login(self.root)
        again = self.client.post(reverse("mfa_verify"), {"code": code})
        self.assertContains(again, "incorrecto o ya usado")

    def test_next_must_be_local(self) -> None:
        self._enrol()
        self.client.force_login(self.root)
        response = self.client.post(
            reverse("mfa_verify"), {"code": self._code(), "next": "//evil.test/"}
        )
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_recovery_code_works_once(self) -> None:
        self._enrol()
        MFARecoveryCode.objects.create(
            user=self.root, code_hash=mfa.hash_recovery("ABCDE-FGHJK")
        )
        self.client.force_login(self.root)
        ok = self.client.post(reverse("mfa_verify"), {"code": "abcde fghjk"})
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(
            AuditLog.objects.filter(action="mfa.recovery_code_used").exists()
        )

        self.client.logout()
        self.client.force_login(self.root)
        again = self.client.post(reverse("mfa_verify"), {"code": "ABCDE-FGHJK"})
        self.assertEqual(again.status_code, 200)

    def test_lockout_after_five_failures(self) -> None:
        self._enrol()
        self.client.force_login(self.root)
        for _ in range(5):
            self.client.post(reverse("mfa_verify"), {"code": "000000"})
        locked = self.client.post(reverse("mfa_verify"), {"code": self._code()})
        self.assertContains(locked, "Demasiados intentos")
        self.assertNotIn("mfa_ok", self.client.session)

    def test_api_login_requires_otp(self) -> None:
        url = "/api/auth/login"
        creds = {"email": "root@gourmet.test", "password": "x12345678"}
        self.assertEqual(
            self.client.post(url, creds, content_type="application/json").status_code,
            403,
        )

        self._enrol()
        missing = self.client.post(url, creds, content_type="application/json")
        self.assertEqual(missing.status_code, 401)
        ok = self.client.post(
            url, {**creds, "otp": self._code()}, content_type="application/json"
        )
        self.assertEqual(ok.status_code, 200)
        self.assertIn("token", ok.json())

    def test_reset_command(self) -> None:
        self._enrol()
        MFARecoveryCode.objects.create(user=self.root, code_hash="x")
        out = StringIO()
        call_command("reset_mfa", "ROOT@gourmet.test", stdout=out)
        self.assertFalse(MFADevice.objects.exists())
        self.assertFalse(MFARecoveryCode.objects.exists())
        self.assertIn("enrols again", out.getvalue())
