from __future__ import annotations

from decimal import Decimal

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from gourmet.apps.accounts.models import AuditLog, Role, Tenant, User
from gourmet.apps.menu.models import Category, Product

from .services import OrderService, charges_tax, tax_rate_for

D = Decimal
REGIME_MATRIX = {
    # regime: rates for INC_8, IVA_19, IVA_5, EXENTO
    "none": ("0.00", "0.00", "0.00", "0.00"),
    "inc": ("0.08", "0.19", "0.05", "0.00"),
    "iva": ("0.19", "0.19", "0.05", "0.00"),
}
TYPES = ("INC_8", "IVA_19", "IVA_5", "EXENTO")


class TaxRegimeTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        cat = Category.objects.create(tenant=self.tenant, name="Platos")
        self.food = Product.objects.create(
            tenant=self.tenant, category=cat, name="Arepa", price=D("10000")
        )

    def _regime(self, regime: str) -> None:
        Tenant.objects.filter(pk=self.tenant.pk).update(tax_regime=regime)
        self.tenant.refresh_from_db()

    def test_rate_matrix(self) -> None:
        for regime, rates in REGIME_MATRIX.items():
            self.tenant.tax_regime = regime
            for tax_type, rate in zip(TYPES, rates, strict=True):
                got = tax_rate_for(tax_type, self.tenant)
                assert got == D(rate), (regime, tax_type, got)

    def test_empty_regime_follows_the_server_flag(self) -> None:
        with override_settings(TAX_RESPONSIBLE=True):
            assert tax_rate_for("INC_8", self.tenant) == D("0.08")
            assert charges_tax(None)
        with override_settings(TAX_RESPONSIBLE=False):
            assert tax_rate_for("INC_8", self.tenant) == D("0.00")
            self._regime("inc")  # an explicit regime wins over the server flag
            assert tax_rate_for("INC_8", self.tenant) == D("0.08")

    @override_settings(TAX_RESPONSIBLE=True)
    def test_regime_overrides_server_flag_in_totals(self) -> None:
        self._regime("none")
        order = OrderService.create(tenant=self.tenant)
        OrderService.add_item(order.pk, self.food.pk, 1, "")
        assert OrderService.checkout(order.pk).total == D("10000.00")

    def test_open_order_keeps_rates_of_items_already_added(self) -> None:
        self._regime("inc")
        order = OrderService.create(tenant=self.tenant)
        OrderService.add_item(order.pk, self.food.pk, 1, "")
        self._regime("iva")
        OrderService.add_item(order.pk, self.food.pk, 1, "")
        rates = sorted(i.tax_rate for i in order.items.all())
        assert rates == [D("0.08"), D("0.19")]
        # 10000 x 1.08 + 10000 x 1.19
        assert OrderService.checkout(order.pk).total == D("22700.00")

    @override_settings(TAX_RESPONSIBLE=True)
    def test_receipt_says_not_responsible(self) -> None:
        self._regime("none")
        order = OrderService.create(tenant=self.tenant)
        OrderService.add_item(order.pk, self.food.pk, 1, "")
        admin = User.objects.create_superuser(email="s@test.com", password="x12345678")
        self.client.force_login(admin)
        receipt = self.client.get(reverse("print_receipt", args=[order.pk]))
        assert "No responsable de IVA ni INC" in receipt.content.decode()

    def test_link_checkout_preview_uses_regime(self) -> None:
        self._regime("iva")
        Tenant.objects.filter(pk=self.tenant.pk).update(order_link_enabled=True)
        self.client.post(
            reverse("link_add", args=["casa"]),
            {"product_id": self.food.pk, "quantity": 1},
        )
        page = self.client.get(reverse("link_checkout", args=["casa"]))
        assert page.context["tax"] == D("1900.00")

    def test_only_superadmin_changes_fiscal_data_and_it_is_audited(self) -> None:
        url = reverse("superadmin_tenant_detail", args=[self.tenant.pk])
        data = {
            "action": "update_tenant",
            "name": "Casa",
            "slug": "casa",
            "business_nit": "900123-4",
            "tax_regime": "iva",
            "auto_close_minutes": "30",
            "font_pair": "clasica",
            "is_active": "on",
        }
        tenant_admin = User.objects.create_user(
            email="a@test.com",
            password="x12345678",
            tenant=self.tenant,
            is_staff=True,
            role=Role.objects.create(tenant=self.tenant, name="admin"),
        )
        staff = Client()
        staff.force_login(tenant_admin)
        assert staff.post(url, data).status_code in (403, 404)
        self.tenant.refresh_from_db()
        assert self.tenant.tax_regime == ""

        root = User.objects.create_superuser(email="s@test.com", password="x12345678")
        self.client.force_login(root)
        self.client.post(url, {**data, "tax_regime": "bogus"})
        self.tenant.refresh_from_db()
        assert self.tenant.tax_regime == ""  # unknown values are ignored
        self.client.post(url, data)
        self.tenant.refresh_from_db()
        assert self.tenant.tax_regime == "iva"
        logs = AuditLog.objects.filter(action="tenant.fiscal", tenant=self.tenant)
        assert logs.count() == 2  # NIT set, then regime set
        assert logs.filter(detail__contains="regimen ''->'iva'").exists()
