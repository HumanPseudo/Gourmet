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


class LoyaltyTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.customer = Customer.objects.create(
            tenant=self.tenant, name="Ana", phone="3001112233"
        )
        self.product = Product.objects.create(
            tenant=self.tenant,
            category=Category.objects.create(tenant=self.tenant, name="C"),
            name="Plato",
            price=Decimal("25000"),
        )

    def _order(self, qty: int = 2) -> Order:
        order = OrderService.create(table_id=None, tenant=self.tenant)
        order.customer = self.customer
        order.save(update_fields=["customer"])
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=qty,
            product_price=self.product.price,
            status=OrderItem.Status.SERVED,
        )
        return OrderService.checkout(order.pk, tenant=self.tenant)

    def test_closing_an_order_earns_points_once(self) -> None:
        order = self._order()  # 50.000 -> 50 points at 1 per $1.000
        OrderService.close(order.pk, tenant=self.tenant)
        self.customer.refresh_from_db()
        assert self.customer.points == 50
        from .loyalty import settle

        settle(Order.objects.get(pk=order.pk))  # e.g. reopened and closed again
        self.customer.refresh_from_db()
        assert self.customer.points == 50

    def test_redeem_discounts_total_and_spends_points(self) -> None:
        self.customer.points = 300
        self.customer.save()
        order = self._order()
        order = OrderService.redeem_points(order.pk, 200, tenant=self.tenant)
        # 200 points x $10 = $2.000 off
        assert order.points_discount == Decimal("2000.00")
        assert order.total == Decimal("48000.00")
        OrderService.close(order.pk, tenant=self.tenant)
        self.customer.refresh_from_db()
        # 300 - 200 + 48 earned on the paid total
        assert self.customer.points == 148
        kinds = set(self.customer.loyalty_entries.values_list("kind", flat=True))
        assert kinds == {"earn", "redeem"}

    def test_cannot_redeem_more_than_balance_or_without_customer(self) -> None:
        self.customer.points = 10
        self.customer.save()
        order = self._order()
        try:
            OrderService.redeem_points(order.pk, 11, tenant=self.tenant)
            raise AssertionError("over-redeem allowed")
        except ValueError:
            pass
        order.customer = None
        order.save(update_fields=["customer"])
        try:
            OrderService.redeem_points(order.pk, 5, tenant=self.tenant)
            raise AssertionError("redeem without customer allowed")
        except ValueError:
            pass

    def test_discount_never_exceeds_total_and_tenant_rates_apply(self) -> None:
        self.tenant.loyalty_point_value = 1000
        self.tenant.loyalty_points_per_1000 = 0
        self.tenant.save()
        self.customer.points = 500
        self.customer.save()
        order = self._order(qty=1)  # 25.000
        order = OrderService.redeem_points(order.pk, 100, tenant=self.tenant)
        assert order.total == Decimal("0.00")
        OrderService.close(order.pk, tenant=self.tenant)
        self.customer.refresh_from_db()
        assert self.customer.points == 400  # nothing earned at 0 per $1.000

    def test_redeem_view_and_customer_page(self) -> None:
        admin = User.objects.create_superuser(email="l@test.com", password="x")
        self.client.force_login(admin)
        self.customer.points = 50
        self.customer.save()
        order = self._order()
        self.client.post(
            reverse("order_redeem_points", args=[order.pk]), {"points": "20"}
        )
        order.refresh_from_db()
        assert order.points_redeemed == 20
        page = self.client.get(reverse("customer_detail", args=[self.customer.pk]))
        assert page.status_code == 200
        assert b"customer-points" in page.content


class CreditTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.customer = Customer.objects.create(
            tenant=self.tenant,
            name="Ana",
            phone="3001112233",
            credit_limit=Decimal("100000"),
        )
        self.product = Product.objects.create(
            tenant=self.tenant,
            category=Category.objects.create(tenant=self.tenant, name="C"),
            name="Plato",
            price=Decimal("30000"),
        )
        self.admin = User.objects.create_superuser(email="cr@test.com", password="x")

    def _order(self, customer=None) -> Order:
        order = OrderService.create(table_id=None, tenant=self.tenant)
        order.customer = customer or self.customer
        order.save(update_fields=["customer"])
        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=1,
            product_price=self.product.price,
            status=OrderItem.Status.SERVED,
        )
        return OrderService.checkout(order.pk, tenant=self.tenant)

    def test_credit_sale_and_abono_update_balance_and_statement(self) -> None:
        from .credit import balance, customer_statement, register_payment

        order = self._order()
        OrderService.pay(order.pk, "credit", order.total, "", tenant=self.tenant)
        assert balance(self.customer) == Decimal("30000.00")
        register_payment(self.customer, Decimal("10000"), "cash", "", self.admin)
        assert balance(self.customer) == Decimal("20000.00")
        lines = customer_statement(self.customer)
        assert [line.balance for line in lines] == [Decimal("30000"), Decimal("20000")]
        try:
            register_payment(self.customer, Decimal("25000"), "cash", "", self.admin)
            raise AssertionError("overpayment accepted")
        except ValueError:
            pass

    def test_credit_respects_limit_and_requires_customer(self) -> None:
        self.customer.credit_limit = Decimal("50000")
        self.customer.save()
        first = self._order()
        OrderService.pay(first.pk, "credit", first.total, "", tenant=self.tenant)
        second = self._order()
        try:
            OrderService.pay(second.pk, "credit", second.total, "", tenant=self.tenant)
            raise AssertionError("over the limit")
        except ValueError as exc:
            assert "Cupo disponible" in str(exc)
        stranger = Customer.objects.create(tenant=self.tenant, name="B", phone="3009")
        third = self._order(customer=stranger)
        try:
            OrderService.pay(third.pk, "credit", third.total, "", tenant=self.tenant)
            raise AssertionError("no credit limit")
        except ValueError:
            pass

    def test_close_report_counts_cash_abonos_not_credit(self) -> None:
        from gourmet.apps.orders.views import _close_summary

        from .credit import register_payment

        order = self._order()
        OrderService.pay(order.pk, "credit", order.total, "", tenant=self.tenant)
        OrderService.close(order.pk, tenant=self.tenant)
        register_payment(self.customer, Decimal("5000"), "cash", "", self.admin)
        summary = _close_summary(timezone.localdate(), self.tenant)
        assert summary["total_cash"] == Decimal("5000.00")
        assert summary["collected"] == Decimal("5000.00")
        assert ("A crédito (por cobrar)", Decimal("30000.00")) in summary["by_method"]

    def test_overview_views_and_reminder(self) -> None:
        self.client.force_login(self.admin)
        order = self._order()
        OrderService.pay(order.pk, "credit", order.total, "", tenant=self.tenant)
        page = self.client.get(reverse("accounts_overview"))
        assert page.status_code == 200
        assert page.context["total_receivable"] == Decimal("30000.00")
        reminder = self.client.post(
            reverse("customer_balance_reminder", args=[self.customer.pk])
        )
        assert reminder["Location"].startswith("https://wa.me/573001112233?text=")
        self.client.post(
            reverse("customer_credit", args=[self.customer.pk]),
            {"action": "payment", "amount": "30000", "method": "transfer"},
        )
        detail = self.client.get(reverse("customer_detail", args=[self.customer.pk]))
        assert detail.context["credit_balance"] == Decimal("0.00")
        assert len(detail.context["statement"]) == 2
        self.client.post(
            reverse("customer_credit", args=[self.customer.pk]),
            {"action": "limit", "credit_limit": "0"},
        )
        self.customer.refresh_from_db()
        assert self.customer.credit_limit == Decimal("0")

    def test_waiter_cannot_manage_credit(self) -> None:
        waiter = User.objects.create_user(
            email="w@test.com",
            password="x",
            tenant=self.tenant,
            is_staff=True,
            role=Role.objects.create(tenant=self.tenant, name="waiter"),
        )
        self.client.force_login(waiter)
        self.client.post(
            reverse("customer_credit", args=[self.customer.pk]),
            {"action": "limit", "credit_limit": "999999"},
        )
        self.customer.refresh_from_db()
        assert self.customer.credit_limit == Decimal("100000")
