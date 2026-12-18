from __future__ import annotations

import json

from django.test import TestCase, override_settings
from django.urls import reverse

from gourmet.apps.accounts.models import AuthToken, Role, User


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AuthEndpointTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(
            email="user@test.com",
            name="User",
            password="pass1234",
        )
        self.staff = User.objects.create_user(
            email="staff@test.com",
            name="Staff",
            password="pass1234",
            is_staff=True,
        )
        self.token = AuthToken.create_token(self.staff)

    def _post(self, path: str, data: dict, token: str | None = None) -> dict:
        headers = {"content_type": "application/json"}
        if token:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        response = self.client.post(
            path,
            data=json.dumps(data),
            **headers,  # type: ignore[arg-type]
        )
        return {"status": response.status_code, "data": response.json()}

    def _get(self, path: str, token: str | None = None) -> dict:
        headers = {}
        if token:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        response = self.client.get(path, **headers)  # type: ignore[arg-type]
        return {"status": response.status_code, "data": response.json()}

    def _delete(self, path: str, token: str | None = None) -> dict:
        headers = {}
        if token:
            headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        response = self.client.delete(path, **headers)  # type: ignore[arg-type]
        return {"status": response.status_code, "data": response.json()}

    def test_register_creates_user_and_token(self) -> None:
        result = self._post(
            "/api/auth/register",
            {"email": "new@test.com", "name": "New", "password": "Pass1234!"},
        )
        assert result["status"] == 201
        assert "token" in result["data"]
        assert result["data"]["user"]["email"] == "new@test.com"
        assert User.objects.filter(email="new@test.com").exists()

    def test_register_returns_400_for_duplicate_email(self) -> None:
        result = self._post(
            "/api/auth/register",
            {"email": "user@test.com", "name": "Dup", "password": "Pass1234!"},
        )
        assert result["status"] == 400

    def test_register_returns_400_for_weak_password(self) -> None:
        result = self._post(
            "/api/auth/register",
            {"email": "weak@test.com", "name": "Weak", "password": "short"},
        )
        assert result["status"] == 400

    def test_login_with_valid_credentials(self) -> None:
        result = self._post(
            "/api/auth/login",
            {"email": "user@test.com", "password": "pass1234"},
        )
        assert result["status"] == 200
        assert "token" in result["data"]
        assert result["data"]["user"]["email"] == "user@test.com"

    def test_login_with_invalid_password(self) -> None:
        result = self._post(
            "/api/auth/login",
            {"email": "user@test.com", "password": "wrong"},
        )
        assert result["status"] == 401

    def test_login_with_nonexistent_email(self) -> None:
        result = self._post(
            "/api/auth/login",
            {"email": "nobody@test.com", "password": "pass1234"},
        )
        assert result["status"] == 401

    def test_logout_deletes_token(self) -> None:
        result = self._post("/api/auth/logout", {}, token=self.token.plaintext)
        assert result["status"] == 200
        assert not AuthToken.objects.filter(key=self.token.key).exists()

    def test_me_returns_authenticated_user(self) -> None:
        result = self._get("/api/auth/me", token=self.token.plaintext)
        assert result["status"] == 200
        assert result["data"]["email"] == "staff@test.com"

    def test_me_returns_401_without_token(self) -> None:
        result = self._get("/api/auth/me")
        assert result["status"] == 401


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AdminEndpointTests(TestCase):
    def setUp(self) -> None:
        self.admin = User.objects.create_superuser(
            email="admin@test.com",
            password="admin1234",
            name="Admin",
        )
        self.token = AuthToken.create_token(self.admin)

    def _post(self, path: str, data: dict, token: str | None = None) -> dict:
        headers = {"content_type": "application/json"}
        if token is None:
            token = self.token.plaintext
        headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        response = self.client.post(
            path,
            data=json.dumps(data),
            **headers,  # type: ignore[arg-type]
        )
        return {"status": response.status_code, "data": response.json()}

    def _get(self, path: str, token: str | None = None) -> dict:
        headers = {}
        if token is None:
            token = self.token.plaintext
        headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        response = self.client.get(path, **headers)  # type: ignore[arg-type]
        return {"status": response.status_code, "data": response.json()}

    def _put(self, path: str, data: dict, token: str | None = None) -> dict:
        headers = {"content_type": "application/json"}
        if token is None:
            token = self.token.plaintext
        headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        response = self.client.put(
            path,
            data=json.dumps(data),
            **headers,  # type: ignore[arg-type]
        )
        return {"status": response.status_code, "data": response.json()}

    def _delete(self, path: str, token: str | None = None) -> dict:
        headers = {}
        if token is None:
            token = self.token.plaintext
        headers["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        response = self.client.delete(path, **headers)  # type: ignore[arg-type]
        return {"status": response.status_code, "data": response.json()}

    def test_create_role(self) -> None:
        result = self._post("/api/admin/roles", {"name": "Manager"})
        assert result["status"] == 201
        assert result["data"]["name"] == "Manager"

    def test_create_role_duplicate(self) -> None:
        Role.objects.create(name="Manager")
        result = self._post("/api/admin/roles", {"name": "Manager"})
        assert result["status"] == 400

    def test_list_roles(self) -> None:
        Role.objects.create(name="Cook")
        Role.objects.create(name="Server")
        result = self._get("/api/admin/roles")
        assert result["status"] == 200
        assert result["data"]["count"] == 2
        assert len(result["data"]["items"]) == 2

    def test_get_role(self) -> None:
        role = Role.objects.create(name="Bartender")
        result = self._get(f"/api/admin/roles/{role.pk}")
        assert result["status"] == 200
        assert result["data"]["name"] == "Bartender"

    def test_update_role(self) -> None:
        role = Role.objects.create(name="Old")
        result = self._put(f"/api/admin/roles/{role.pk}", {"name": "Updated"})
        assert result["status"] == 200
        assert result["data"]["name"] == "Updated"

    def test_delete_role(self) -> None:
        role = Role.objects.create(name="Temp")
        result = self._delete(f"/api/admin/roles/{role.pk}")
        assert result["status"] == 200
        assert not Role.objects.filter(pk=role.pk).exists()

    def test_list_users(self) -> None:
        result = self._get("/api/admin/users")
        assert result["status"] == 200
        items = result["data"].get("items", result["data"])
        assert any(u["email"] == "admin@test.com" for u in items)

    def test_get_user(self) -> None:
        result = self._get(f"/api/admin/users/{self.admin.pk}")
        assert result["status"] == 200
        assert result["data"]["email"] == "admin@test.com"

    def test_non_staff_cannot_access_admin(self) -> None:
        user = User.objects.create_user(email="regular@test.com", password="pass1234")
        user_token = AuthToken.create_token(user)
        result = self._get("/api/admin/roles", token=user_token.plaintext)
        assert result["status"] == 403


class UserRolePropertyTests(TestCase):
    """Role convenience properties used to gate navbar/menu links."""

    def _staff(self, role_name: str | None) -> User:
        role = Role.objects.create(name=role_name) if role_name else None
        return User.objects.create_user(
            email=f"{role_name or 'none'}@test.com",
            password="pass1234",
            is_staff=True,
            role=role,
        )

    def test_admin_role(self) -> None:
        user = self._staff("admin")
        assert user.is_admin
        assert not user.is_waiter
        assert not user.is_kitchen

    def test_waiter_role(self) -> None:
        user = self._staff("waiter")
        assert user.is_waiter
        assert not user.is_admin
        assert not user.is_kitchen

    def test_kitchen_role(self) -> None:
        user = self._staff("kitchen")
        assert user.is_kitchen
        assert not user.is_admin
        assert not user.is_waiter

    def test_superuser_is_admin_without_role(self) -> None:
        user = User.objects.create_superuser(email="root@test.com", password="pass1234")
        assert user.is_admin
        assert not user.is_waiter
        assert not user.is_kitchen

    def test_role_requires_staff(self) -> None:
        role = Role.objects.create(name="admin")
        user = User.objects.create_user(
            email="inactive-staff@test.com", password="pass1234", role=role
        )
        assert not user.is_admin


class NavbarVisibilityTests(TestCase):
    """The home page must only link to areas the role can actually open,
    so a kitchen user no longer sees POS/Floor links that return 403."""

    def _staff(self, role_name: str) -> User:
        role = Role.objects.create(name=role_name)
        return User.objects.create_user(
            email=f"{role_name}@test.com",
            password="pass1234",
            is_staff=True,
            role=role,
        )

    def test_kitchen_user_sees_kitchen_not_pos(self) -> None:
        self.client.force_login(self._staff("kitchen"))
        body = self.client.get("/").content.decode()
        assert 'href="/pos/kitchen/"' in body
        assert 'href="/pos/"' not in body

    def test_waiter_user_sees_pos(self) -> None:
        self.client.force_login(self._staff("waiter"))
        body = self.client.get("/").content.decode()
        assert 'href="/pos/"' in body


ENSURE_SUPERUSER = "gourmet.apps.accounts.management.commands.ensure_superuser"


class SecurityHardeningTests(TestCase):
    def setUp(self) -> None:
        from django.core.cache import cache

        cache.clear()
        self.user = User.objects.create_user(
            email="lock@test.com", password="correct-horse-9", is_staff=True
        )

    def _web_login(self, password: str):
        return self.client.post(
            "/accounts/login/", {"username": "lock@test.com", "password": password}
        )

    def test_web_login_locks_after_repeated_failures(self) -> None:
        for _ in range(5):
            self._web_login("wrong")
        response = self._web_login("correct-horse-9")
        assert response.status_code == 200
        errors = response.context["form"].errors.as_data()["__all__"]
        assert errors[0].code == "locked"

    def test_web_login_success_resets_counter(self) -> None:
        for _ in range(4):
            self._web_login("wrong")
        assert self._web_login("correct-horse-9").status_code == 302

    def test_api_login_locks_after_repeated_failures(self) -> None:
        url = "/api/auth/login"
        bad = {"email": "lock@test.com", "password": "wrong"}
        for _ in range(5):
            self.client.post(url, bad, content_type="application/json")
        good = {"email": "lock@test.com", "password": "correct-horse-9"}
        response = self.client.post(url, good, content_type="application/json")
        assert response.status_code == 429

    def test_expired_api_token_is_rejected_and_deleted(self) -> None:
        from datetime import timedelta

        from django.utils import timezone

        token = AuthToken.create_token(self.user)
        AuthToken.objects.filter(pk=token.pk).update(
            created=timezone.now() - timedelta(hours=721)
        )
        response = self.client.get(
            "/api/auth/me", HTTP_AUTHORIZATION=f"Bearer {token.plaintext}"
        )
        assert response.status_code == 401
        assert not AuthToken.objects.filter(pk=token.pk).exists()

    def test_ensure_superuser_skips_without_password_in_production(self) -> None:
        from unittest import mock

        from django.core.management import call_command

        with (
            mock.patch(
                "gourmet.apps.accounts.management.commands.ensure_superuser.config"
            ) as cfg,
            mock.patch.dict(
                "os.environ", {"SUPERUSER_EMAIL": "root@test.com"}, clear=False
            ),
        ):
            cfg.DJANGO_ENV = "production"
            import os

            os.environ.pop("SUPERUSER_PASSWORD", None)
            call_command("ensure_superuser")
        assert not User.objects.filter(email="root@test.com").exists()

    def test_ensure_superuser_rejects_weak_password_in_production(self) -> None:
        from unittest import mock

        from django.core.management import CommandError, call_command

        env = {"SUPERUSER_EMAIL": "root@test.com", "SUPERUSER_PASSWORD": "admin"}
        with (
            mock.patch(
                "gourmet.apps.accounts.management.commands.ensure_superuser.config"
            ) as cfg,
            mock.patch.dict("os.environ", env),
            self.assertRaises(CommandError),
        ):
            cfg.DJANGO_ENV = "production"
            call_command("ensure_superuser")

    def test_deploy_check_flags_wildcard_allowed_hosts(self) -> None:
        from .checks import wildcard_allowed_hosts

        with self.settings(ALLOWED_HOSTS=["*"]):
            assert [e.id for e in wildcard_allowed_hosts(None)] == ["gourmet.E001"]
        with self.settings(ALLOWED_HOSTS=["pos.example.com"]):
            assert wildcard_allowed_hosts(None) == []

    def test_login_events_are_audited(self) -> None:
        from .models import AuditLog

        self._web_login("wrong")
        self._web_login("correct-horse-9")
        actions = list(AuditLog.objects.values_list("action", flat=True))
        assert "auth.login_failed" in actions
        assert "auth.login" in actions


class TenantBrandingFormTests(TestCase):
    def setUp(self) -> None:
        from .models import Tenant

        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        root = User.objects.create_superuser(email="root@test.com", password="x1234567")
        self.client.force_login(root)
        self.url = reverse("superadmin_tenant_detail", args=[self.tenant.pk])
        self.base = {"action": "update_tenant", "name": "Casa", "slug": "casa"}

    def _png(self, size: int = 0):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(buf, "PNG")
        return SimpleUploadedFile(
            "logo.png", buf.getvalue() + b"0" * size, content_type="image/png"
        )

    def test_saves_logo_and_colour(self) -> None:
        self.client.post(
            self.url, {**self.base, "accent_color": "#AA0000", "logo": self._png()}
        )
        self.tenant.refresh_from_db()
        assert self.tenant.accent_color == "#aa0000"
        assert (self.tenant.logo.name or "").startswith("tenants/casa/logo-")
        self.tenant.logo.delete(save=False)

    def test_default_picker_colour_means_no_accent(self) -> None:
        self.client.post(self.url, {**self.base, "accent_color": "#8a6a43"})
        self.tenant.refresh_from_db()
        assert self.tenant.accent_color == ""

    def test_rejects_svg_and_oversized_logo(self) -> None:
        from django.core.files.uploadedfile import SimpleUploadedFile

        svg = SimpleUploadedFile("x.svg", b"<svg onload=alert(1)>", "image/svg+xml")
        self.client.post(self.url, {**self.base, "logo": svg})
        self.client.post(self.url, {**self.base, "logo": self._png(3 * 1024 * 1024)})
        self.tenant.refresh_from_db()
        assert not self.tenant.logo

    def test_invalid_colour_in_db_is_not_injected(self) -> None:
        from .context_processors import branding

        self.tenant.accent_color = "red;}body{"
        request = type("R", (), {"tenant": self.tenant, "user": None})()
        assert branding(request)["brand"]["accent"] == ""


class HashedTokenTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(
            email="tok@test.com", password="correct-horse-9"
        )

    def test_only_the_hash_is_stored_and_login_token_works(self) -> None:
        import hashlib
        import json

        response = self.client.post(
            "/api/auth/login",
            data=json.dumps({"email": "tok@test.com", "password": "correct-horse-9"}),
            content_type="application/json",
        )
        raw = response.json()["token"]
        stored = AuthToken.objects.get(user=self.user).key
        assert stored == hashlib.sha256(raw.encode()).hexdigest()
        assert raw != stored
        ok = self.client.get("/api/auth/me", HTTP_AUTHORIZATION=f"Bearer {raw}")
        assert ok.status_code == 200
        # A leaked database value is not a usable token.
        leaked = self.client.get("/api/auth/me", HTTP_AUTHORIZATION=f"Bearer {stored}")
        assert leaked.status_code == 401
