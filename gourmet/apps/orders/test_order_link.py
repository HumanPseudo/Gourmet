from __future__ import annotations

from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from gourmet.apps.accounts.models import Role, Tenant, User
from gourmet.apps.customers.models import Customer
from gourmet.apps.menu.models import Category, Product

from .link_views import LINK_MAX_PER_HOUR
from .models import Order, OrderItem


class OrderLinkTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(
            name="Casa", slug="casa", order_link_enabled=True
        )
        cat = Category.objects.create(tenant=self.tenant, name="Platos")
        self.ajiaco = Product.objects.create(
            tenant=self.tenant,
            category=cat,
            name="Ajiaco",
            price=Decimal("20000"),
            tax_type="EXENTO",
        )
        other = Tenant.objects.create(name="Otra", slug="otra", order_link_enabled=True)
        self.foreign = Product.objects.create(
            tenant=other,
            category=Category.objects.create(tenant=other, name="C"),
            name="Ajeno",
            price=Decimal("1000"),
        )

    def _add(self, product: Product, qty: int = 1, client: Client | None = None):
        return (client or self.client).post(
            reverse("link_add", args=["casa"]),
            {"product_id": product.pk, "quantity": qty},
        )

    def _order(self, client: Client | None = None, **extra):
        data = {
            "customer_name": "Ana",
            "customer_phone": "+57 300 123 4567",
            "fulfillment": "pickup",
            "consent": "1",
            **extra,
        }
        return (client or self.client).post(
            reverse("link_checkout", args=["casa"]), data
        )

    def test_link_is_off_until_the_restaurant_enables_it(self) -> None:
        Tenant.objects.filter(pk=self.tenant.pk).update(order_link_enabled=False)
        assert self.client.get(reverse("link_menu", args=["casa"])).status_code == 404
        assert self._add(self.ajiaco).status_code == 404

    def test_menu_shows_only_own_products(self) -> None:
        page = self.client.get(reverse("link_menu", args=["casa"])).content.decode()
        assert "Ajiaco" in page
        assert "Ajeno" not in page
        assert self._add(self.foreign).status_code == 400
        modal = reverse("link_product_modal", args=["casa", self.foreign.pk])
        assert self.client.get(modal).status_code == 404

    def test_order_goes_to_kitchen_with_contact_details(self) -> None:
        Customer.objects.create(tenant=self.tenant, name="Ana", phone="3001234567")
        self._add(self.ajiaco, 2)
        response = self._order(notes="sin cebolla")
        order = Order.objects.get()
        assert response["Location"] == reverse(
            "link_order_status", args=["casa", order.pk]
        )
        assert order.tenant == self.tenant
        assert order.source == Order.Source.LINK
        assert order.table is None
        assert order.customer_phone == "3001234567"
        assert order.customer is not None
        assert order.notes == "sin cebolla"
        assert order.total == Decimal("40000.00")
        assert order.items.get().status == OrderItem.Status.PENDING
        # cart emptied: checkout now sends back to the menu
        checkout = self.client.get(reverse("link_checkout", args=["casa"]))
        assert checkout.status_code == 302

        status = self.client.get(response["Location"])
        assert "Recibido" in status.content.decode()
        # another browser cannot read the order
        assert Client().get(response["Location"]).status_code == 404

    def test_checkout_validation(self) -> None:
        self._add(self.ajiaco)
        response = self._order(consent="", customer_phone="12")
        page = response.content.decode()
        assert "Escribe un teléfono válido" in page
        assert "tratamiento de tus datos" in page
        # delivery is refused unless the restaurant offers it
        assert (
            "Elige cómo recibir" in self._order(fulfillment="delivery").content.decode()
        )
        Tenant.objects.filter(pk=self.tenant.pk).update(order_link_delivery=True)
        assert "dirección" in self._order(fulfillment="delivery").content.decode()
        self._order(fulfillment="delivery", delivery_address="Cra 7 # 12-30")
        order = Order.objects.get()
        assert order.fulfillment == Order.Fulfillment.DELIVERY
        assert order.delivery_address == "Cra 7 # 12-30"

    def test_rate_limit_per_connection(self) -> None:
        for _ in range(LINK_MAX_PER_HOUR):
            self._add(self.ajiaco)
            self._order()
        self._add(self.ajiaco)
        page = self._order().content.decode()
        assert "Demasiados pedidos" in page
        assert Order.objects.count() == LINK_MAX_PER_HOUR

    def test_staff_settings_and_kitchen_label(self) -> None:
        admin = User.objects.create_user(
            email="a@test.com",
            password="admin1234",
            tenant=self.tenant,
            is_staff=True,
            role=Role.objects.create(tenant=self.tenant, name="admin"),
        )
        self._add(self.ajiaco)
        self._order()
        staff = Client()
        staff.force_login(admin)
        page = staff.get(reverse("link_settings")).content.decode()
        assert "/pedir/casa/" in page
        assert "Ana" in page
        assert staff.get(reverse("link_qr"))["Content-Type"] == "image/png"

        staff.post(
            reverse("link_settings"),
            {"enabled": "1", "delivery": "1", "whatsapp": "300 123 4567"},
        )
        self.tenant.refresh_from_db()
        assert self.tenant.order_link_delivery
        assert self.tenant.whatsapp_phone == "573001234567"

        kitchen = staff.get(reverse("kitchen")).content.decode()
        assert "Link · Ana" in kitchen
        detail = staff.get(reverse("order_detail", args=[Order.objects.get().pk]))
        assert "3001234567" in detail.content.decode()

        staff.post(reverse("link_settings"), {})
        assert self.client.get(reverse("link_menu", args=["casa"])).status_code == 404
