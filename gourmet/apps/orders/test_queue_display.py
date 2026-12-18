from __future__ import annotations

from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from gourmet.apps.accounts.models import Role, Tenant, User
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.tables.models import Table

from .models import Order, OrderItem
from .services import OrderService


class QueueDisplayTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa", queue_token="tok")
        cat = Category.objects.create(tenant=self.tenant, name="Platos")
        self.product = Product.objects.create(
            tenant=self.tenant, category=cat, name="Arepa", price=Decimal("5000")
        )
        self.admin = User.objects.create_user(
            email="a@test.com",
            password="admin1234",
            tenant=self.tenant,
            is_staff=True,
            role=Role.objects.create(tenant=self.tenant, name="admin"),
        )

    def _order(self, status: str, name: str = "Ana María", **kw) -> Order:
        order = OrderService.create(tenant=self.tenant, customer_name=name, **kw)
        OrderService.add_item(order.pk, self.product.pk, 1, "")
        order.items.update(status=status)
        return order

    def test_daily_ticket_per_restaurant(self) -> None:
        first = self._order("pending")
        second = self._order("pending")
        other = Tenant.objects.create(name="Otra", slug="otra")
        assert (first.ticket, second.ticket) == (1, 2)
        assert Order.objects.create(tenant=other).ticket == 1

    def test_queue_splits_preparing_and_ready(self) -> None:
        pending = self._order("pending")
        cooking = self._order("preparing")
        ready = self._order("ready")
        self._order("served")  # handed over: off the board
        mixed = self._order("ready")
        OrderItem.objects.filter(order=mixed).update(status="cancelled")
        table = Table.objects.create(tenant=self.tenant, code="M1", capacity=4)
        self._order("pending", table_id=table.pk)  # table service: not shown
        other = Tenant.objects.create(name="Otra", slug="otra")
        Order.objects.create(tenant=other)

        queue = OrderService.pickup_queue(self.tenant)
        assert queue["preparing"] == [pending, cooking]
        assert queue["ready"] == [ready]

    def test_display_needs_the_secret_token(self) -> None:
        self._order("ready", name="Ana María")
        page = self.client.get(reverse("queue_display", args=["tok"]))
        html = page.content.decode()
        assert page.status_code == 200
        assert "Ana" in html
        assert "María" not in html  # first name only on a public screen
        board = self.client.get(reverse("queue_board", args=["tok"]))
        assert ">1<" in board.content.decode()
        assert self.client.get(reverse("queue_display", args=["x"])).status_code == 404
        Tenant.objects.filter(pk=self.tenant.pk).update(queue_token="")
        assert self.client.get("/cola//").status_code == 404

    def test_admin_rotates_and_turns_off_the_screen(self) -> None:
        staff = Client()
        staff.force_login(self.admin)
        assert "/cola/tok/" in staff.get(reverse("queue_settings")).content.decode()
        staff.post(reverse("queue_settings"), {"action": "new"})
        self.tenant.refresh_from_db()
        assert self.tenant.queue_token not in ("", "tok")
        assert (
            self.client.get(reverse("queue_display", args=["tok"])).status_code == 404
        )
        new = reverse("queue_display", args=[self.tenant.queue_token])
        assert self.client.get(new).status_code == 200
        staff.post(reverse("queue_settings"), {"action": "off"})
        assert self.client.get(new).status_code == 404

    def test_turn_on_receipt_and_kitchen(self) -> None:
        order = self._order("pending", name="Luis")
        staff = Client()
        staff.force_login(self.admin)
        assert "#1 Luis" in staff.get(reverse("kitchen")).content.decode()
        receipt = staff.get(reverse("print_receipt", args=[order.pk]))
        assert "Turno 1" in receipt.content.decode()
