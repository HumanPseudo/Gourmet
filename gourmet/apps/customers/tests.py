from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gourmet.apps.accounts.models import Role, Tenant, User
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.orders.models import Order, OrderItem, Promotion
from gourmet.apps.orders.services import OrderService
from gourmet.apps.reservations.models import Reservation
from gourmet.apps.reservations.services import ReservationService

from .models import Customer, normalize_phone
from .services import find_or_create, with_stats


@override_settings(TAX_RESPONSIBLE=False)
class CustomerTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.admin = User.objects.create_superuser(
            email="cust@test.com", password="admin1234"
        )
        self.client.force_login(self.admin)
        self.product = Product.objects.create(
            category=Category.objects.create(name="Platos"),
            name="Bandeja",
            price=Decimal("20000"),
        )

    def _closed_order(self, customer: Customer | None) -> Order:
        order = OrderService.create(table_id=None, tenant=self.tenant)
        Order.objects.filter(pk=order.pk).update(customer=customer)
        OrderService.add_item(order.pk, self.product.pk, 1, "")
        order.items.update(status=OrderItem.Status.SERVED)
        order = OrderService.checkout(order.pk)
        OrderService.pay(order.pk, "cash", order.total, "")
        return OrderService.close(order.pk)

    def test_phone_normalisation_and_uniqueness(self) -> None:
        assert normalize_phone("+57 300-123 4567") == "3001234567"
        a = find_or_create(self.tenant, "300 123 4567", "Ana")
        b = find_or_create(self.tenant, "+573001234567", "Otra")
        assert a == b
        assert a is not None and a.name == "Ana"
        assert find_or_create(self.tenant, "123", "X") is None
        other = Tenant.objects.create(name="Otra", slug="otra")
        assert find_or_create(other, "3001234567", "Ana") != a

    def test_reservation_links_customer_by_phone(self) -> None:
        r = ReservationService.create(
            customer_name="Ana",
            customer_phone="3001234567",
            party_size=2,
            reserved_for=timezone.now() + timedelta(days=1),
            table_id=None,
            notes="",
            tenant=self.tenant,
        )
        assert r.customer is not None
        assert r.customer.phone == "3001234567"
        assert Customer.objects.count() == 1

    def test_assign_customer_to_order_and_allergies_on_kitchen_ticket(self) -> None:
        order = OrderService.create(table_id=None, tenant=self.tenant)
        OrderService.add_item(order.pk, self.product.pk, 1, "")
        self.client.post(
            reverse("order_set_customer", args=[order.pk]),
            {"phone": "3109998877", "name": "Luis"},
        )
        order.refresh_from_db()
        assert order.customer is not None and order.customer.name == "Luis"
        order.customer.allergies = "maní"
        order.customer.save()
        ticket = self.client.get(reverse("print_kitchen", args=[order.pk]))
        self.assertContains(ticket, "ALERGIAS: MANÍ")
        detail = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertContains(detail, "Alergias: maní")

    def test_stats_and_frequent_list(self) -> None:
        ana = find_or_create(self.tenant, "3001111111", "Ana")
        luis = find_or_create(self.tenant, "3002222222", "Luis")
        for _ in range(3):
            self._closed_order(ana)
        self._closed_order(luis)
        stats = {c.name: c for c in with_stats(Customer.objects.all())}
        assert stats["Ana"].visits == 3  # type: ignore[attr-defined]
        assert stats["Ana"].total_spent == Decimal("60000.00")  # type: ignore[attr-defined]
        page = self.client.get(reverse("customer_list"))
        names = [c.name for c in page.context["customers"]]
        assert names[:2] == ["Ana", "Luis"]
        search = self.client.get(reverse("customer_list"), {"q": "222"})
        assert [c.name for c in search.context["customers"]] == ["Luis"]

    def test_frequent_customer_promotion(self) -> None:
        Promotion.objects.create(
            tenant=self.tenant, name="Frecuente", value=Decimal("10"), min_visits=2
        )
        ana = find_or_create(self.tenant, "3001111111", "Ana")
        first = self._closed_order(ana)
        assert first.promotion is None
        self._closed_order(ana)
        third = self._closed_order(ana)
        assert third.promotion is not None
        assert third.total == Decimal("18000.00")
        stranger = self._closed_order(None)
        assert stranger.promotion is None

    def test_delete_erases_personal_data_but_keeps_orders(self) -> None:
        ana = find_or_create(self.tenant, "3001111111", "Ana")
        order = self._closed_order(ana)
        Order.objects.filter(pk=order.pk).update(customer_name="Ana")
        Reservation.objects.create(
            tenant=self.tenant,
            customer=ana,
            customer_name="Ana",
            customer_phone="3001111111",
            reserved_for=timezone.make_aware(datetime(2027, 1, 5, 20)),
        )
        assert ana is not None
        self.client.post(reverse("customer_delete", args=[ana.pk]))
        assert not Customer.objects.exists()
        order.refresh_from_db()
        assert order.customer is None and order.customer_name == ""
        r = Reservation.objects.get()
        assert r.customer_phone == "" and r.customer_name == "Cliente eliminado"

    def test_waiter_of_other_tenant_cannot_see_customer(self) -> None:
        ana = find_or_create(self.tenant, "3001111111", "Ana")
        assert ana is not None
        other = Tenant.objects.create(name="Otra", slug="otra")
        waiter = User.objects.create_user(
            email="w@test.com",
            password="admin1234",
            tenant=other,
            is_staff=True,
            role=Role.objects.create(tenant=other, name="waiter"),
        )
        self.client.force_login(waiter)
        url = reverse("customer_detail", args=[ana.pk])
        assert self.client.get(url).status_code == 404
        assert self.client.post(
            reverse("customer_delete", args=[ana.pk])
        ).status_code in (
            403,
            404,
        )
        assert Customer.objects.filter(pk=ana.pk).exists()
