"""Stock per branch, and a shared menu with per-branch availability and price."""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from gourmet.apps.accounts.branches import branch_scope, create_branch
from gourmet.apps.accounts.models import Branch, Role, Tenant, User
from gourmet.apps.menu import branch_menu
from gourmet.apps.menu.models import BranchProduct, Category, Product
from gourmet.apps.orders.models import Order, OrderItem
from gourmet.apps.orders.services import OrderService
from gourmet.apps.tables.models import Table

from . import stock
from .models import (
    BranchStock,
    InventoryItem,
    InventoryMovement,
    ProductRecipe,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
)

D = Decimal


def _staff(tenant: Tenant, email: str, role: str = "admin", branch=None) -> User:
    return User.objects.create_user(
        email=email,
        password="x12345678",
        tenant=tenant,
        is_staff=True,
        branch=branch,
        role=Role.objects.get_or_create(tenant=tenant, name=role)[0],
    )


class Base(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.main = Branch.objects.get(tenant=self.tenant)
        self.north = create_branch(self.tenant, "Norte")
        cat = Category.objects.create(tenant=self.tenant, name="Platos")
        self.ajiaco = Product.objects.create(
            tenant=self.tenant,
            category=cat,
            name="Ajiaco",
            price=D("20000"),
            tax_type="EXENTO",
        )
        self.papa = InventoryItem.objects.create(
            tenant=self.tenant, name="Papa", unit="kg", cost_price=D("4000")
        )
        ProductRecipe.objects.create(
            product=self.ajiaco, item=self.papa, quantity=D("1")
        )
        stock.set_levels(self.papa, self.main, stock=D("10"), min_stock=D("2"))
        stock.set_levels(self.papa, self.north, stock=D("3"), min_stock=D("5"))


class BranchStockTests(Base):
    def _cook(self, branch: Branch) -> OrderItem:
        with branch_scope(branch):
            order = OrderService.create(table_id=None, tenant=self.tenant)
            item = OrderService.add_item(order.pk, self.ajiaco.pk, 2, "")
            OrderService.set_item_status(order.pk, item.pk, "preparing")
        return item

    def test_kitchen_takes_from_the_branch_that_cooks(self) -> None:
        item = self._cook(self.north)
        self.assertEqual(stock.stock_of(self.papa, self.north), D("1"))
        self.assertEqual(stock.stock_of(self.papa, self.main), D("10"))
        mv = InventoryMovement._base_manager.get(reference="cocina:preparado")
        self.assertEqual(mv.branch, self.north)
        # Reverting gives it back to the same branch.
        with branch_scope(self.north):
            OrderService.set_item_status(item.order_id, item.pk, "pending")
        self.assertEqual(stock.stock_of(self.papa, self.north), D("3"))

    def test_not_enough_in_this_branch_takes_nothing(self) -> None:
        stock.set_levels(self.papa, self.north, stock=D("1"))
        self._cook(self.north)
        self.assertEqual(stock.stock_of(self.papa, self.north), D("1"))

    def test_inventory_page_and_adjust_use_the_active_branch(self) -> None:
        owner = _staff(self.tenant, "o@casa.test")
        self.client.force_login(owner)
        self.client.post(reverse("switch_branch"), {"branch": self.north.pk})
        page = self.client.get(reverse("inventory_list"))
        items = {i.name: i for i in page.context["items"]}
        self.assertEqual(items["Papa"].stock, D("3"))
        self.assertEqual([i.name for i in page.context["low_stock"]], ["Papa"])
        self.assertContains(page, "Stock de Norte")
        self.client.post(
            reverse("inventory_adjust", args=[self.papa.pk]), {"quantity": "4"}
        )
        self.assertEqual(stock.stock_of(self.papa, self.north), D("7"))
        self.assertEqual(stock.stock_of(self.papa, self.main), D("10"))

    def test_branch_staff_only_see_their_movements(self) -> None:
        self._cook(self.main)
        self._cook(self.north)
        manager = _staff(self.tenant, "m@casa.test", branch=self.north)
        self.client.force_login(manager)
        shown = list(self.client.get(reverse("movement_list")).context["movements"])
        self.assertTrue(shown)
        self.assertTrue(all(m.branch_id == self.north.pk for m in shown))

    def test_purchase_lands_in_its_branch_and_costs_the_company(self) -> None:
        supplier = Supplier.objects.create(tenant=self.tenant, name="Abastos")
        with branch_scope(self.north):
            po = PurchaseOrder.objects.create(tenant=self.tenant, supplier=supplier)
        PurchaseOrderLine.objects.create(
            purchase_order=po, item=self.papa, quantity=D("13"), unit_cost=D("5300")
        )
        from .purchasing import receive

        receive(po, {})
        self.assertEqual(po.branch, self.north)
        self.assertEqual(stock.stock_of(self.papa, self.north), D("16"))
        self.assertEqual(stock.stock_of(self.papa, self.main), D("10"))
        self.papa.refresh_from_db()
        # Company stock 13 kg at 4000 + 13 kg at 5300 -> 4650
        self.assertEqual(self.papa.cost_price, D("4650.00"))

    def test_transfer_between_branches(self) -> None:
        owner = _staff(self.tenant, "o@casa.test")
        self.client.force_login(owner)
        url = reverse("inventory_transfer")
        self.client.post(
            url, {"item": self.papa.pk, "to": self.north.pk, "quantity": "4"}
        )
        self.assertEqual(stock.stock_of(self.papa, self.main), D("6"))
        self.assertEqual(stock.stock_of(self.papa, self.north), D("7"))
        # More than there is: refused, nothing moves.
        self.client.post(
            url, {"item": self.papa.pk, "to": self.north.pk, "quantity": "99"}
        )
        self.assertEqual(stock.stock_of(self.papa, self.main), D("6"))
        other = Tenant.objects.create(name="Otra", slug="otra")
        self.client.post(
            url,
            {
                "item": self.papa.pk,
                "to": Branch.default_for(other.pk).pk,
                "quantity": "1",
            },
        )
        self.client.post(url, {"item": "nope", "to": self.north.pk, "quantity": "1"})
        self.assertEqual(stock.stock_of(self.papa, self.main), D("6"))
        page = self.client.get(reverse("inventory_list"))
        self.assertContains(page, 'data-testid="stock-by-branch"')

    def test_pos_flags_use_the_branch_stock(self) -> None:
        stock.set_levels(self.papa, self.north, stock=D("0"))
        waiter = _staff(self.tenant, "w@casa.test", "waiter", branch=self.north)
        self.client.force_login(waiter)
        flags = self.client.get(reverse("pos")).context["out_of_stock_json"]
        self.assertIn(str(self.ajiaco.pk), flags)
        self.client.force_login(_staff(self.tenant, "c@casa.test", "waiter", self.main))
        flags = self.client.get(reverse("pos")).context["out_of_stock_json"]
        self.assertNotIn(str(self.ajiaco.pk), flags)

    def test_level_rows_are_unique_even_without_branch(self) -> None:
        loose = InventoryItem.objects.create(name="Sal", unit="kg")
        stock.set_levels(loose, None, stock=D("1"))
        stock.add(loose, D("2"), None, "manual:in")
        self.assertEqual(BranchStock.objects.filter(item=loose).count(), 1)
        self.assertEqual(stock.stock_of(loose, None), D("3"))


class BranchMenuTests(Base):
    def setUp(self) -> None:
        super().setUp()
        BranchProduct.objects.create(
            product=self.ajiaco, branch=self.north, price=D("23000")
        )
        self.hidden = Product.objects.create(
            tenant=self.tenant,
            category=self.ajiaco.category,
            name="Bandeja",
            price=D("30000"),
            tax_type="EXENTO",
        )
        BranchProduct.objects.create(
            product=self.hidden, branch=self.north, is_available=False
        )

    def test_orders_charge_the_branch_price_and_refuse_hidden(self) -> None:
        with branch_scope(self.north):
            order = OrderService.create(table_id=None, tenant=self.tenant)
            item = OrderService.add_item(order.pk, self.ajiaco.pk, 1, "")
            with self.assertRaises(ValueError):
                OrderService.add_item(order.pk, self.hidden.pk, 1, "")
        self.assertEqual(item.product_price, D("23000"))
        main_order = OrderService.create(table_id=None, tenant=self.tenant)
        self.assertEqual(
            OrderService.add_item(main_order.pk, self.ajiaco.pk, 1, "").product_price,
            D("20000"),
        )

    def test_pos_api_lists_the_branch_menu(self) -> None:
        waiter = _staff(self.tenant, "w@casa.test", "waiter", branch=self.north)
        self.client.force_login(waiter)
        items = self.client.get("/api/menu/products").json()["items"]
        self.assertEqual({p["name"]: p["price"] for p in items}, {"Ajiaco": "23000.00"})
        self.client.force_login(_staff(self.tenant, "o@casa.test"))  # first branch
        names = {
            p["name"] for p in self.client.get("/api/menu/products").json()["items"]
        }
        self.assertEqual(names, {"Ajiaco", "Bandeja"})

    def test_qr_menu_and_cart_use_the_table_branch(self) -> None:
        with branch_scope(self.north):
            Table.objects.create(tenant=self.tenant, code="N1")
        Tenant.objects.filter(pk=self.tenant.pk).update(domain="testserver")
        menu = self.client.get(reverse("menu_public", args=["N1"]))
        self.assertEqual(
            {p.name: p.shown_price for p in menu.context["products"]},
            {"Ajiaco": D("23000")},
        )
        self.client.post(
            reverse("add_to_cart", args=["N1"]),
            {"product_id": self.hidden.pk, "quantity": 1},
        )
        self.client.post(
            reverse("add_to_cart", args=["N1"]),
            {"product_id": self.ajiaco.pk, "quantity": 1},
        )
        cart = self.client.get(reverse("menu_public", args=["N1"])).context
        self.assertEqual(cart["cart_total"], D("23000.00"))

    def test_settings_page_saves_overrides(self) -> None:
        manager = _staff(self.tenant, "m@casa.test", branch=self.north)
        self.client.force_login(manager)
        url = reverse("branch_menu_settings")
        page = self.client.get(url)
        self.assertContains(page, "Menú de Norte")
        self.client.post(
            url,
            {
                f"price_{self.ajiaco.pk}": "25.000",
                f"available_{self.ajiaco.pk}": "on",
                f"price_{self.hidden.pk}": "",
                f"available_{self.hidden.pk}": "on",
            },
        )
        self.assertEqual(branch_menu.price_for(self.ajiaco, self.north), D("25000"))
        self.assertTrue(branch_menu.sold_in(self.hidden, self.north))
        # Back to the company price and available: the override row goes away.
        self.assertFalse(BranchProduct.objects.filter(product=self.hidden).exists())
        bad = self.client.post(url, {f"price_{self.ajiaco.pk}": "abc"}, follow=True)
        self.assertContains(bad, "Precio inválido")
        self.assertEqual(branch_menu.price_for(self.ajiaco, self.north), D("25000"))
        # A branch manager only edits their own branch.
        self.assertFalse(BranchProduct.objects.filter(branch=self.main).exists())

    def test_superuser_without_branch_is_sent_back(self) -> None:
        root = User.objects.create_superuser(email="r@x.test", password="x12345678")
        self.client.force_login(root)
        self.assertEqual(
            self.client.get(reverse("branch_menu_settings")).status_code, 302
        )


class OrderUnaffectedTests(TestCase):
    def test_tenantless_orders_still_use_the_product_price(self) -> None:
        cat = Category.objects.create(name="Sopas")
        product = Product.objects.create(category=cat, name="Sopa", price=D("9000"))
        order = Order.objects.create()
        item = OrderService.add_item(order.pk, product.pk, 1, "")
        self.assertEqual(item.product_price, D("9000"))
