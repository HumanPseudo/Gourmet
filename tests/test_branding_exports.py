"""Block 1: sales PDF, per-tenant fonts and favicon, transfer QR."""

from __future__ import annotations

import csv
import io
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from gourmet.apps.accounts.context_processors import _fonts
from gourmet.apps.accounts.models import Role, Tenant, User
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.orders.models import Order
from gourmet.apps.orders.services import OrderService


def _png(name: str = "qr.png") -> SimpleUploadedFile:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "black").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


def _staff(tenant: Tenant, email: str, role: str = "admin") -> User:
    return User.objects.create_user(
        email=email,
        password="x",
        tenant=tenant,
        role=Role.objects.create(tenant=tenant, name=role),
        is_staff=True,
    )


def _closed_order(tenant: Tenant, price: str, payments: list[tuple[str, str]]) -> Order:
    cat = Category.objects.create(tenant=tenant, name=f"C{price}")
    product = Product.objects.create(
        tenant=tenant,
        category=cat,
        name=f"P{price}",
        price=Decimal(price),
        tax_type="EXENTO",
    )
    order = OrderService.create(table_id=None, tenant=tenant)
    OrderService.add_item(order.pk, product.pk, 1, "")
    OrderService.checkout(order.pk)
    for method, amount in payments:
        OrderService.pay(order.pk, method, Decimal(amount), "")
    Order.objects.filter(pk=order.pk).update(status=Order.Status.CLOSED)
    return order


class SalesPdfTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.other = Tenant.objects.create(name="Otra", slug="otra")
        self.client.force_login(_staff(self.tenant, "a@casa.test"))

    def test_pdf_totals_match_csv(self) -> None:
        _closed_order(self.tenant, "10000", [("cash", "4000"), ("transfer", "6000")])
        _closed_order(self.tenant, "25000", [("card", "25000")])
        _closed_order(self.other, "99000", [("cash", "99000")])

        resp = self.client.get(reverse("sales_pdf"))
        assert resp.status_code == 200
        assert resp["Content-Type"] == "application/pdf"
        pdf = resp.content
        assert pdf.startswith(b"%PDF")

        rows = list(
            csv.reader(
                io.StringIO(self.client.get(reverse("sales_csv")).content.decode())
            )
        )[1:]
        csv_total = sum(Decimal(r[6]) for r in {r[0]: r for r in rows}.values())
        csv_paid = sum(Decimal(r[8]) for r in rows)
        assert csv_total == Decimal("35000") and csv_paid == Decimal("35000")
        assert b"Total ventas: $35.000" in pdf
        assert b"Total pagado: $35.000" in pdf
        assert b"rdenes: 2" in pdf
        assert b"99.000" not in pdf  # other tenant's sale

    def test_empty_day_still_renders(self) -> None:
        resp = self.client.get(
            reverse("sales_pdf"), {"desde": "2020-01-01", "hasta": "2020-01-02"}
        )
        assert resp.status_code == 200
        assert b"Total ventas: $0" in resp.content

    def test_waiter_cannot_export(self) -> None:
        self.client.force_login(_staff(self.tenant, "w@casa.test", role="waiter"))
        assert self.client.get(reverse("sales_pdf")).status_code == 403


class BrandingTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        root = User.objects.create_superuser(email="root@test.com", password="x1234567")
        self.client.force_login(root)
        self.url = reverse("superadmin_tenant_detail", args=[self.tenant.pk])
        self.base = {"action": "update_tenant", "name": "Casa", "slug": "casa"}

    def test_font_pairs_come_from_closed_list(self) -> None:
        moderna = _fonts("moderna")
        assert "family=Playfair+Display" in moderna["url"]
        assert "family=Inter" in moderna["url"]
        assert moderna["custom"]
        assert not _fonts("clasica")["custom"]
        hacked = _fonts('x";}</style><script>')
        assert hacked["display"] == "Cormorant Garamond" and not hacked["custom"]

    def test_superadmin_saves_font_and_transfer_qr(self) -> None:
        self.client.post(
            self.url,
            {
                **self.base,
                "font_pair": "amable",
                "transfer_info": "Nequi 3001234567",
                "transfer_qr": _png(),
            },
        )
        self.tenant.refresh_from_db()
        assert self.tenant.font_pair == "amable"
        assert self.tenant.transfer_info == "Nequi 3001234567"
        assert (self.tenant.transfer_qr.name or "").startswith(
            "tenants/casa/transfer-qr-"
        )
        self.tenant.transfer_qr.delete(save=False)

    def test_unknown_font_is_rejected(self) -> None:
        self.client.post(self.url, {**self.base, "font_pair": "comic-sans"})
        self.tenant.refresh_from_db()
        assert self.tenant.font_pair == "clasica"

    def test_staff_page_uses_tenant_font_and_default_favicon(self) -> None:
        Tenant.objects.filter(pk=self.tenant.pk).update(font_pair="moderna")
        self.client.force_login(_staff(self.tenant, "a@casa.test"))
        html = self.client.get(reverse("order_list")).content.decode()
        assert "Playfair+Display" in html
        assert '--font-display: "Playfair Display"' in html
        assert "favicon.svg" in html


class TransferQrTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(
            name="Casa", slug="casa", transfer_info="Bancolombia 123-456"
        )
        self.other = Tenant.objects.create(name="Otra", slug="otra")
        self.order = OrderService.create(table_id=None, tenant=self.tenant)

    def test_shown_on_order_and_receipt_with_balance(self) -> None:
        self.client.force_login(_staff(self.tenant, "a@casa.test"))
        detail = self.client.get(reverse("order_detail", args=[self.order.pk]))
        assert b"Bancolombia 123-456" in detail.content
        cat = Category.objects.create(tenant=self.tenant, name="C")
        p = Product.objects.create(
            tenant=self.tenant,
            category=cat,
            name="P",
            price=Decimal("5000"),
            tax_type="EXENTO",
        )
        OrderService.add_item(self.order.pk, p.pk, 1, "")
        OrderService.checkout(self.order.pk)
        receipt = self.client.get(reverse("print_receipt", args=[self.order.pk]))
        assert b"Paga por transferencia" in receipt.content
        OrderService.pay(self.order.pk, "cash", Decimal("5000"), "")
        receipt = self.client.get(reverse("print_receipt", args=[self.order.pk]))
        assert b"Paga por transferencia" not in receipt.content

    def test_other_tenant_never_sees_it(self) -> None:
        mine = OrderService.create(table_id=None, tenant=self.other)
        self.client.force_login(_staff(self.other, "b@otra.test"))
        detail = self.client.get(reverse("order_detail", args=[mine.pk]))
        assert detail.status_code == 200
        assert b"Bancolombia" not in detail.content
        assert b"transfer-qr" not in detail.content
