"""Multi-branch (sucursal): scoping, assignment, consolidated views, public pages."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from gourmet.apps.customers import credit
from gourmet.apps.customers.models import Customer
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.orders.models import Order, Payment
from gourmet.apps.orders.services import OrderService
from gourmet.apps.reservations.models import Reservation
from gourmet.apps.tables.models import Table

from .branches import branch_scope, create_branch, deactivate_problem
from .models import AuthToken, Branch, Role, Tenant, User


def _staff(tenant: Tenant, email: str, role: str, branch: Branch | None = None):
    return User.objects.create_user(
        email=email,
        password="x12345678",
        tenant=tenant,
        is_staff=True,
        branch=branch,
        role=Role.objects.get_or_create(tenant=tenant, name=role)[0],
    )


def _closed_sale(tenant: Tenant, branch: Branch, price: str) -> Order:
    with branch_scope(branch):
        cat, _ = Category.objects.get_or_create(tenant=tenant, name="Platos")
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
        OrderService.pay(order.pk, "cash", Decimal(price), "")
    Order._base_manager.filter(pk=order.pk).update(status=Order.Status.CLOSED)
    return order


class BranchBasicsTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.main = Branch.objects.get(tenant=self.tenant)
        self.north = create_branch(self.tenant, "Norte", "Calle 100")

    def test_new_company_starts_with_principal(self) -> None:
        self.assertEqual(self.main.name, "Principal")
        self.assertEqual(Branch.default_for(self.tenant.pk), self.main)

    def test_slug_is_unique_in_the_company(self) -> None:
        self.assertEqual(self.north.slug, "norte")
        with self.assertRaises(ValueError):
            create_branch(self.tenant, "norte")
        other = Tenant.objects.create(name="Otra", slug="otra")
        self.assertEqual(create_branch(other, "Norte").slug, "norte")

    def test_rows_get_the_active_branch_or_their_tables(self) -> None:
        self.assertEqual(Order.objects.create(tenant=self.tenant).branch, self.main)
        with branch_scope(self.north):
            order = Order.objects.create(tenant=self.tenant)
            table = Table.objects.create(tenant=self.tenant, code="N1")
        self.assertEqual(order.branch, self.north)
        # Anonymous QR order: no scope, the table says where it is.
        self.assertEqual(
            Order.objects.create(tenant=self.tenant, table=table).branch, self.north
        )

    def test_branch_of_another_company_is_refused(self) -> None:
        other = Tenant.objects.create(name="Otra", slug="otra")
        with self.assertRaises(ValidationError):
            Order.objects.create(
                tenant=self.tenant, branch=Branch.default_for(other.pk)
            )

    def test_tickets_restart_per_branch(self) -> None:
        a1 = Order.objects.create(tenant=self.tenant)
        with branch_scope(self.north):
            n1 = Order.objects.create(tenant=self.tenant)
            n2 = Order.objects.create(tenant=self.tenant)
        self.assertEqual((a1.ticket, n1.ticket, n2.ticket), (1, 1, 2))

    def test_table_codes_stay_unique_in_the_company(self) -> None:
        # The public QR URL is /menu/mesa/<code>/, without the branch.
        from gourmet.apps.tables.schemas import TableIn
        from gourmet.apps.tables.services import TableService

        Table.objects.create(tenant=self.tenant, code="M1")
        with branch_scope(self.north), self.assertRaises(ValueError):
            TableService.create(TableIn(code="M1", capacity=4), tenant=self.tenant)

    def test_branch_with_rows_cannot_be_deleted_but_the_company_can(self) -> None:
        from django.db.models import RestrictedError

        with branch_scope(self.north):
            Order.objects.create(tenant=self.tenant)
        _staff(self.tenant, "n@casa.test", "waiter", self.north)
        with self.assertRaises(RestrictedError):
            self.north.delete()
        self.tenant.delete()
        self.assertFalse(Branch.objects.exists())

    def test_cannot_deactivate_last_branch_or_one_with_staff(self) -> None:
        _staff(self.tenant, "n@casa.test", "waiter", self.north)
        self.assertIn("usuarios", deactivate_problem(self.north) or "")
        self.main.is_active = False
        self.main.save()
        self.north.users.all().delete()
        self.assertIn("al menos una", deactivate_problem(self.north) or "")


class BranchIsolationTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.main = Branch.objects.get(tenant=self.tenant)
        self.north = create_branch(self.tenant, "Norte")
        self.main_order = Order.objects.create(
            tenant=self.tenant, customer_name="Cliente Centro"
        )
        with branch_scope(self.north):
            self.north_order = Order.objects.create(
                tenant=self.tenant, customer_name="Cliente Norte"
            )
            self.north_table = Table.objects.create(tenant=self.tenant, code="N1")
        Table.objects.create(tenant=self.tenant, code="C1")

    def test_branch_waiter_only_sees_their_branch(self) -> None:
        waiter = _staff(self.tenant, "w@casa.test", "waiter", self.north)
        self.client.force_login(waiter)
        listing = self.client.get(reverse("order_list"))
        self.assertContains(listing, "Cliente Norte")
        self.assertNotContains(listing, "Cliente Centro")
        detail = self.client.get(reverse("order_detail", args=[self.main_order.pk]))
        self.assertEqual(detail.status_code, 404)

    def test_branch_waiter_cannot_switch(self) -> None:
        waiter = _staff(self.tenant, "w@casa.test", "waiter", self.north)
        self.client.force_login(waiter)
        self.client.post(reverse("switch_branch"), {"branch": self.main.pk})
        listing = self.client.get(reverse("order_list"))
        self.assertNotContains(listing, "Cliente Centro")

    def test_api_token_is_scoped_too(self) -> None:
        waiter = _staff(self.tenant, "w@casa.test", "waiter", self.north)
        api = Client(
            HTTP_AUTHORIZATION=f"Bearer {AuthToken.create_token(waiter).plaintext}"
        )
        self.assertEqual(api.get(f"/api/orders/{self.main_order.pk}").status_code, 404)
        self.assertEqual(api.get(f"/api/orders/{self.north_order.pk}").status_code, 200)
        ids = [o["id"] for o in api.get("/api/orders/active").json()]
        self.assertEqual(ids, [str(self.north_order.pk)])

    def test_api_owner_picks_branch_by_header(self) -> None:
        owner = _staff(self.tenant, "o@casa.test", "admin")
        token = AuthToken.create_token(owner).plaintext
        api = Client(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_BRANCH="norte")
        ids = [o["id"] for o in api.get("/api/orders/active").json()]
        self.assertEqual(ids, [str(self.north_order.pk)])
        bad = Client(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_BRANCH="nope")
        self.assertEqual(bad.get("/api/orders/active").status_code, 404)

    def test_owner_switches_branch(self) -> None:
        owner = _staff(self.tenant, "o@casa.test", "admin")
        self.client.force_login(owner)
        page = self.client.get(reverse("order_list"))
        self.assertContains(page, "Cliente Centro")  # first branch by default
        self.assertContains(page, 'id="branch-switch"')
        self.client.post(
            reverse("switch_branch"), {"branch": self.north.pk, "next": "/pos/orders/"}
        )
        page = self.client.get(reverse("order_list"))
        self.assertContains(page, "Cliente Norte")
        self.assertNotContains(page, "Cliente Centro")

    def test_owner_cannot_switch_into_another_company(self) -> None:
        owner = _staff(self.tenant, "o@casa.test", "admin")
        other = Tenant.objects.create(name="Otra", slug="otra")
        self.client.force_login(owner)
        self.client.post(
            reverse("switch_branch"), {"branch": Branch.default_for(other.pk).pk}
        )
        self.client.post(reverse("switch_branch"), {"branch": "not-a-uuid"})
        self.assertContains(self.client.get(reverse("order_list")), "Cliente Centro")


class ConsolidatedTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.main = Branch.objects.get(tenant=self.tenant)
        self.north = create_branch(self.tenant, "Norte")
        _closed_sale(self.tenant, self.main, "10000")
        _closed_sale(self.tenant, self.north, "25000")

    def test_dashboard_per_branch_and_consolidated(self) -> None:
        self.client.force_login(_staff(self.tenant, "o@casa.test", "admin"))
        url = reverse("dashboard")
        self.assertEqual(self.client.get(url).context["total_sales"], Decimal("10000"))
        north = self.client.get(url, {"sucursal": "norte"})
        self.assertEqual(north.context["total_sales"], Decimal("25000"))
        both = self.client.get(url, {"sucursal": "todas"})
        self.assertEqual(both.context["total_sales"], Decimal("35000"))
        self.assertEqual(
            dict(both.context["by_branch"]),
            {"Principal": Decimal("10000"), "Norte": Decimal("25000")},
        )

    def test_branch_admin_never_sees_consolidated(self) -> None:
        admin = _staff(self.tenant, "a@casa.test", "admin", self.north)
        self.client.force_login(admin)
        both = self.client.get(reverse("dashboard"), {"sucursal": "todas"})
        self.assertEqual(both.context["total_sales"], Decimal("25000"))

    def test_export_has_branch_column(self) -> None:
        self.client.force_login(_staff(self.tenant, "o@casa.test", "admin"))
        csv = self.client.get(reverse("sales_csv"), {"sucursal": "todas"})
        body = csv.content.decode()
        self.assertIn("Sucursal", body.splitlines()[0])
        self.assertIn("Principal", body)
        self.assertIn("Norte", body)

    def test_customer_credit_counts_every_branch(self) -> None:
        customer = Customer.objects.create(
            tenant=self.tenant,
            name="Ana",
            phone="3001112233",
            credit_limit=Decimal(50000),
        )
        for branch in (self.main, self.north):
            with branch_scope(branch):
                order = Order.objects.create(tenant=self.tenant, customer=customer)
                Payment.objects.create(
                    order=order, method="credit", amount=Decimal(10000)
                )
        with branch_scope(self.north):
            self.assertEqual(credit.balance(customer), Decimal("20000.00"))
        self.client.force_login(
            _staff(self.tenant, "w@casa.test", "waiter", self.north)
        )
        detail = self.client.get(reverse("customer_detail", args=[customer.pk]))
        self.assertEqual(len(detail.context["orders"]), 2)


class PublicBranchTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.tenant = Tenant.objects.create(
            name="Casa", slug="casa", order_link_enabled=True, queue_token="tok"
        )
        self.main = Branch.objects.get(tenant=self.tenant)
        self.north = create_branch(self.tenant, "Norte", "Calle 100")
        cat = Category.objects.create(tenant=self.tenant, name="Platos")
        self.product = Product.objects.create(
            tenant=self.tenant,
            category=cat,
            name="Arepa",
            price=Decimal("8000"),
            tax_type="EXENTO",
        )

    def test_order_link_asks_for_the_branch_then_orders_there(self) -> None:
        url = reverse("link_menu", args=["casa"])
        self.assertTemplateUsed(
            self.client.get(url), "pos/customer/link_branch_pick.html"
        )
        self.assertContains(self.client.get(url, {"sucursal": "norte"}), "Arepa")
        self.client.post(
            reverse("link_add", args=["casa"]),
            {"product_id": self.product.pk, "quantity": 1},
        )
        self.client.post(
            reverse("link_checkout", args=["casa"]),
            {
                "customer_name": "Luis",
                "customer_phone": "3001234567",
                "fulfillment": "pickup",
                "consent": "on",
            },
        )
        order = Order._base_manager.get(source=Order.Source.LINK)
        self.assertEqual(order.branch, self.north)

    def test_queue_screen_per_branch(self) -> None:
        with branch_scope(self.north):
            order = OrderService.create(table_id=None, tenant=self.tenant)
            OrderService.add_item(order.pk, self.product.pk, 1, "")
        url = reverse("queue_display", args=["tok"])
        main = self.client.get(url)
        north = self.client.get(url, {"sucursal": "norte"})
        self.assertEqual(main.context["preparing"], [])
        self.assertEqual([o.pk for o in north.context["preparing"]], [order.pk])
        self.assertContains(north, "?sucursal=norte")  # the board poll keeps it

    def test_public_reservation_needs_and_uses_the_branch(self) -> None:
        url = reverse("public_reservation_tenant", args=["casa"])
        when = timezone.localtime() + timedelta(days=1)
        data = {
            "customer_name": "Eva",
            "customer_phone": "3001234567",
            "party_size": 2,
            "date": when.date().isoformat(),
            "time": "19:00",
            "notes": "",
        }
        self.assertContains(self.client.post(url, data), "Elige la sede")
        self.client.post(url, {**data, "sucursal": "norte"})
        self.assertEqual(Reservation._base_manager.get().branch, self.north)


class BranchSettingsTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.main = Branch.objects.get(tenant=self.tenant)
        self.north = create_branch(self.tenant, "Norte")
        self.owner = _staff(self.tenant, "o@casa.test", "admin")
        self.waiter = _staff(self.tenant, "w@casa.test", "waiter")

    def test_owner_assigns_staff_and_edits_branch(self) -> None:
        self.client.force_login(self.owner)
        self.assertContains(
            self.client.get(reverse("settings_hub")), "Quién trabaja dónde"
        )
        self.client.post(
            reverse("user_branch", args=[self.waiter.pk]), {"branch": "norte"}
        )
        self.waiter.refresh_from_db()
        self.assertEqual(self.waiter.branch, self.north)
        self.client.post(
            reverse("branch_update", args=[self.north.pk]),
            {"name": "Norte 100", "address": "Cl 100", "phone": "601"},
        )
        self.north.refresh_from_db()
        self.assertEqual((self.north.name, self.north.slug), ("Norte 100", "norte"))

    def test_owner_cannot_restrict_themselves(self) -> None:
        self.client.force_login(self.owner)
        self.client.post(
            reverse("user_branch", args=[self.owner.pk]), {"branch": "norte"}
        )
        self.owner.refresh_from_db()
        self.assertIsNone(self.owner.branch)

    def test_branch_admin_cannot_manage_branches(self) -> None:
        manager = _staff(self.tenant, "m@casa.test", "admin", self.north)
        self.client.force_login(manager)
        self.assertNotContains(
            self.client.get(reverse("settings_hub")), "Quién trabaja dónde"
        )
        resp = self.client.post(
            reverse("user_branch", args=[self.waiter.pk]), {"branch": "norte"}
        )
        self.assertEqual(resp.status_code, 403)

    def test_superadmin_creates_branches_and_scoped_users(self) -> None:
        root = User.objects.create_superuser(email="root@x.test", password="x12345678")
        self.client.force_login(root)
        url = reverse("superadmin_tenant_detail", args=[self.tenant.pk])
        self.client.post(url, {"action": "create_branch", "branch_name": "Sur"})
        self.assertTrue(Branch.objects.filter(tenant=self.tenant, slug="sur").exists())
        self.client.post(
            url,
            {
                "action": "create_user",
                "email": "s@casa.test",
                "password": "x12345678",
                "role": "waiter",
                "branch": "sur",
            },
        )
        created = User.objects.select_related("branch").get(email="s@casa.test")
        self.assertEqual(
            created.branch, Branch.objects.get(tenant=self.tenant, slug="sur")
        )
        resp = self.client.post(url, {"action": "toggle_branch", "branch_id": "nope"})
        self.assertEqual(resp.status_code, 404)
