from __future__ import annotations

from django.test import Client, TestCase
from django.urls import reverse

from gourmet.apps.inventory.models import WasteReason
from gourmet.apps.menu.models import Category, CategoryAvailabilityRule

from .models import AuditLog, Role, Tenant, User


class SettingsHubTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(
            name="Casa",
            slug="casa",
            business_nit="900123-4",
            tax_regime=Tenant.TaxRegime.INC,
        )
        self.admin = self._user(self.tenant, "admin", "a@casa.test")
        self.client.force_login(self.admin)
        self.other = Tenant.objects.create(name="Otra", slug="otra")
        self.cat = Category.objects.create(tenant=self.tenant, name="Desayunos")

    def _user(self, tenant: Tenant, role: str, email: str) -> User:
        return User.objects.create_user(
            email=email,
            password="x12345678",
            tenant=tenant,
            is_staff=True,
            role=Role.objects.get_or_create(tenant=tenant, name=role)[0],
        )

    def _brand(self, **extra):
        data = {
            "section": "brand",
            "accent_color": "#c2410c",
            "font_pair": "clasica",
            "transfer_info": "Bancolombia ahorros 123",
            "whatsapp_phone": "300 123 4567",
            **extra,
        }
        return self.client.post(reverse("settings_hub"), data)

    def test_hub_shows_fiscal_data_read_only_and_links(self) -> None:
        page = self.client.get(reverse("settings_hub")).content.decode()
        assert "900123-4" in page
        assert "INC 8%" in page
        assert 'name="business_nit"' not in page
        assert 'name="tax_regime"' not in page
        assert reverse("link_settings") in page
        assert reverse("queue_settings") in page

    def test_only_restaurant_admins(self) -> None:
        waiter = Client()
        waiter.force_login(self._user(self.tenant, "waiter", "w@casa.test"))
        assert waiter.get(reverse("settings_hub")).status_code == 403
        root = Client()
        root.force_login(User.objects.create_superuser(email="r@x.test", password="x"))
        assert root.get(reverse("settings_hub")).status_code == 302

    def test_brand_saves_allowed_fields_only(self) -> None:
        response = self._brand(
            business_nit="1", tax_regime="none", slug="hack", name="Hack"
        )
        assert response.status_code == 302
        self.tenant.refresh_from_db()
        assert self.tenant.accent_color == "#c2410c"
        assert self.tenant.whatsapp_phone == "573001234567"
        assert self.tenant.transfer_info == "Bancolombia ahorros 123"
        # fiscal and platform fields are untouched
        assert (self.tenant.business_nit, self.tenant.tax_regime) == ("900123-4", "inc")
        assert (self.tenant.slug, self.tenant.name) == ("casa", "Casa")
        log = AuditLog.objects.get(action="settings.brand")
        assert "accent_color" in log.detail
        assert log.tenant == self.tenant

    def test_empty_colour_does_not_turn_black(self) -> None:
        page = self.client.get(reverse("settings_hub")).content.decode()
        assert 'value="#8a6a43"' in page  # never the browser's black default
        self._brand(accent_color="#8a6a43")
        self.tenant.refresh_from_db()
        assert self.tenant.accent_color == ""

    def test_invalid_values_are_reported_not_saved(self) -> None:
        page = self._brand(accent_color="rojo", whatsapp_phone="12").content.decode()
        assert "Escribe el WhatsApp con indicativo" in page
        response = self.client.post(
            reverse("settings_hub"),
            {"section": "operation", "auto_close_minutes": "5000"},
        )
        assert "Máximo 1.440 minutos" in response.content.decode()
        self.tenant.refresh_from_db()
        assert self.tenant.accent_color == ""
        assert self.tenant.auto_close_minutes == 30
        bogus = self.client.post(reverse("settings_hub"), {"section": "tenant"})
        assert bogus.status_code == 400

    def test_operation_settings(self) -> None:
        self.client.post(
            reverse("settings_hub"),
            {
                "section": "operation",
                "auto_close_minutes": "45",
                "loyalty_points_per_1000": "2",
                "loyalty_point_value": "",
            },
        )
        self.tenant.refresh_from_db()
        assert self.tenant.auto_close_minutes == 45
        assert self.tenant.loyalty_points_per_1000 == 2
        assert self.tenant.loyalty_point_value is None

    def test_waste_reasons_feed_the_cancel_modal(self) -> None:
        board = self.client.get(reverse("pos_to_serve")).content.decode()
        assert "Error de preparación" in board  # defaults until configured

        url = reverse("waste_reason_add")
        self.client.post(url, {"name": "Se quemó"})
        self.client.post(url, {"name": "Se quemó"})  # duplicate is refused
        assert WasteReason.objects.filter(tenant=self.tenant).count() == 1
        board = self.client.get(reverse("pos_to_serve")).content.decode()
        assert "Se quemó" in board
        assert "Error de preparación" not in board

        foreign = WasteReason.objects.create(tenant=self.other, name="Ajeno")
        delete = reverse("waste_reason_delete", args=[foreign.pk])
        assert self.client.post(delete).status_code == 404
        assert WasteReason.objects.filter(pk=foreign.pk).exists()
        own = WasteReason.objects.get(tenant=self.tenant)
        self.client.post(reverse("waste_reason_delete", args=[own.pk]))
        assert not WasteReason.objects.filter(tenant=self.tenant).exists()

    def test_menu_rules(self) -> None:
        url = reverse("menu_rule_add")
        base = {
            "category": self.cat.pk,
            "name": "Mañanas",
            "start_time": "06:00",
            "end_time": "11:00",
        }
        self.client.post(url, base)  # no day chosen
        assert not CategoryAvailabilityRule.objects.exists()
        foreign_cat = Category.objects.create(tenant=self.other, name="X")
        self.client.post(url, {**base, "category": foreign_cat.pk, "monday": "on"})
        assert not CategoryAvailabilityRule.objects.exists()

        self.client.post(url, {**base, "monday": "on", "saturday": "on"})
        rule = CategoryAvailabilityRule.objects.get()
        page = self.client.get(reverse("settings_hub")).content.decode()
        assert "Lu Sá" in page
        self.client.post(reverse("menu_rule_toggle", args=[rule.pk]))
        rule.refresh_from_db()
        assert not rule.is_active

        intruder = Client()
        intruder.force_login(self._user(self.other, "admin", "b@otra.test"))
        for name in ("menu_rule_toggle", "menu_rule_delete"):
            response = intruder.post(reverse(name, args=[rule.pk]))
            assert response.status_code == 404
        self.client.post(reverse("menu_rule_delete", args=[rule.pk]))
        assert not CategoryAvailabilityRule.objects.exists()
