from __future__ import annotations

import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from gourmet.apps.accounts.models import AuthToken, User
from gourmet.apps.inventory.stock import branch_for, set_levels, stock_of
from gourmet.apps.menu.models import Category, Product

from .models import InventoryItem, ProductRecipe


class InventoryAPITests(TestCase):
    def setUp(self) -> None:
        self.admin = User.objects.create_superuser(
            email="admin@test.com",
            password="admin1234",
            name="Admin",
        )
        self.token = AuthToken.create_token(self.admin)
        self.item = InventoryItem.objects.create(
            name="Flour", unit="kg", cost_price=Decimal("1.50")
        )
        set_levels(self.item, None, stock=Decimal("10"), min_stock=Decimal("2"))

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

    def test_list_items(self) -> None:
        sugar = InventoryItem.objects.create(name="Sugar", unit="kg")
        set_levels(sugar, None, stock=Decimal("5"))
        result = self._get("/api/inventory/items")
        assert result["status"] == 200
        assert result["data"]["count"] == 2
        assert len(result["data"]["items"]) == 2

    def test_create_item(self) -> None:
        result = self._post(
            "/api/inventory/items",
            {"name": "Salt", "unit": "kg", "stock": "20.000"},
        )
        assert result["status"] == 201
        assert result["data"]["name"] == "Salt"

    def test_get_item(self) -> None:
        result = self._get(f"/api/inventory/items/{self.item.pk}")
        assert result["status"] == 200
        assert result["data"]["name"] == "Flour"

    def test_update_item(self) -> None:
        result = self._put(
            f"/api/inventory/items/{self.item.pk}",
            {
                "name": "Flour-1kg",
                "unit": "kg",
                "stock": "15.000",
                "min_stock": "3.000",
                "cost_price": "2.00",
            },
        )
        assert result["status"] == 200
        assert result["data"]["stock"] == "15.000"

    def test_delete_item(self) -> None:
        result = self._delete(f"/api/inventory/items/{self.item.pk}")
        assert result["status"] == 200
        assert not InventoryItem.objects.filter(pk=self.item.pk).exists()

    def test_low_stock(self) -> None:
        low = InventoryItem.objects.create(name="Low", unit="unit")
        set_levels(low, None, stock=Decimal("1"), min_stock=Decimal("5"))
        result = self._get("/api/inventory/items/low-stock")
        assert result["status"] == 200
        assert any(i["name"] == "Low" for i in result["data"])

    def test_non_admin_cannot_access(self) -> None:
        user = User.objects.create_user(
            email="user@test.com",
            password="pass1234",
        )
        user_token = AuthToken.create_token(user)
        result = self._post(
            "/api/inventory/items",
            {"name": "Hack", "unit": "kg", "stock": "1"},
            token=user_token.plaintext,
        )
        assert result["status"] == 403

    def test_create_recipe(self) -> None:
        cat = Category.objects.create(name="Food")
        product = Product.objects.create(
            category=cat,
            name="Pizza",
            price=Decimal("10.00"),
        )
        result = self._post(
            "/api/inventory/recipes",
            {
                "product_id": str(product.pk),
                "item_id": str(self.item.pk),
                "quantity": "0.500",
            },
        )
        assert result["status"] == 201
        assert result["data"]["quantity"] == "0.500"

    def test_list_recipes(self) -> None:
        cat = Category.objects.create(name="Food")
        product = Product.objects.create(
            category=cat,
            name="Bread",
            price=Decimal("5.00"),
        )
        ProductRecipe.objects.create(
            product=product,
            item=self.item,
            quantity=Decimal("0.300"),
        )
        result = self._get("/api/inventory/recipes")
        assert result["status"] == 200
        assert result["data"]["count"] == 1

    def test_delete_recipe(self) -> None:
        cat = Category.objects.create(name="Food")
        product = Product.objects.create(
            category=cat,
            name="Cake",
            price=Decimal("15.00"),
        )
        recipe = ProductRecipe.objects.create(
            product=product,
            item=self.item,
            quantity=Decimal("0.200"),
        )
        result = self._delete(f"/api/inventory/recipes/{recipe.pk}")
        assert result["status"] == 200
        assert not ProductRecipe.objects.filter(pk=recipe.pk).exists()


class CostRiseAlertTests(TestCase):
    def test_cost_rise_is_flagged_on_inventory_page(self) -> None:
        from decimal import Decimal

        from gourmet.apps.accounts.models import User
        from gourmet.apps.menu.models import Category, Product

        from .models import InventoryItem, ProductRecipe

        admin = User.objects.create_superuser(email="c@test.com", password="x1234567")
        self.client.force_login(admin)
        item = InventoryItem.objects.create(
            name="Papa", unit="kg", cost_price=Decimal("4000")
        )
        product = Product.objects.create(
            category=Category.objects.create(name="S"),
            name="Ajiaco",
            price=Decimal("20000"),
        )
        ProductRecipe.objects.create(product=product, item=item, quantity=Decimal(1))
        self.client.post(
            reverse("inventory_list"),
            {
                "action": "edit",
                "item_id": item.pk,
                "name": "Papa",
                "unit": "kg",
                "min_stock": "0",
                "cost_price": "5000",
            },
        )
        item.refresh_from_db()
        assert item.previous_cost_price == Decimal("4000")
        assert item.cost_increase_pct == Decimal("25.0")
        response = self.client.get(reverse("inventory_list"))
        self.assertContains(response, "+25.0%")
        self.assertContains(response, "Ajiaco")

    def test_cost_drop_is_not_flagged(self) -> None:
        from decimal import Decimal

        from .models import InventoryItem

        item = InventoryItem(name="Sal", unit="kg", cost_price=Decimal("10"))
        item.set_cost_price(Decimal("8"))
        assert item.cost_increase_pct is None


class PurchasingTests(TestCase):
    def setUp(self) -> None:
        from decimal import Decimal

        from gourmet.apps.accounts.models import Tenant, User

        from .models import InventoryItem, Supplier

        self.D = Decimal
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.admin = User.objects.create_superuser(
            email="buy@test.com", password="admin1234"
        )
        self.client.force_login(self.admin)
        self.papa = InventoryItem.objects.create(
            tenant=self.tenant,
            name="Papa",
            unit="kg",
            cost_price=Decimal("4000"),
        )
        self.branch = branch_for(self.tenant)
        set_levels(self.papa, self.branch, stock=Decimal("10"), min_stock=Decimal("20"))
        self.supplier = Supplier.objects.create(
            tenant=self.tenant, name="Abastos", phone="3005556677"
        )

    def _po(self, qty="10", cost="5000"):
        from .models import PurchaseOrder, PurchaseOrderLine

        po = PurchaseOrder.objects.create(tenant=self.tenant, supplier=self.supplier)
        PurchaseOrderLine.objects.create(
            purchase_order=po,
            item=self.papa,
            quantity=self.D(qty),
            unit_cost=self.D(cost),
        )
        return po

    def test_weighted_average_cost(self) -> None:
        from .purchasing import weighted_cost

        # 10 kg at 4000 + 10 kg at 5000 -> 4500
        assert weighted_cost(self.papa, self.D("10"), self.D("5000")) == self.D(
            "4500.00"
        )
        set_levels(self.papa, self.branch, stock=self.D("0"))
        assert weighted_cost(self.papa, self.D("5"), self.D("6000")) == self.D(
            "6000.00"
        )

    def test_receive_updates_stock_cost_movement_and_alert(self) -> None:
        from .models import InventoryMovement, PurchaseOrder

        po = self._po()
        line = po.lines.get()
        self.client.post(
            reverse("purchase_action", args=[po.pk, "receive"]),
            {f"qty_{line.pk}": "8", f"cost_{line.pk}": "5000"},
        )
        po.refresh_from_db()
        self.papa.refresh_from_db()
        assert po.status == PurchaseOrder.Status.RECEIVED
        assert stock_of(self.papa, self.branch) == self.D("18")
        # (10*4000 + 8*5000) / 18 = 4444.44
        assert self.papa.cost_price == self.D("4444.44")
        assert self.papa.previous_cost_price == self.D("4000")
        assert self.papa.cost_increase_pct == self.D("11.1")
        mv = InventoryMovement.objects.get(type="in")
        assert mv.quantity == self.D("8") and mv.reference == f"compra:{po.short_id}"
        assert po.total == self.D("40000.00")  # received qty x cost
        # Receiving twice is refused.
        again = self.client.post(
            reverse("purchase_action", args=[po.pk, "receive"]),
            {f"qty_{line.pk}": "8", f"cost_{line.pk}": "5000"},
        )
        assert again.status_code == 302
        self.papa.refresh_from_db()
        assert stock_of(self.papa, self.branch) == self.D("18")

    def test_status_flow_and_cancel(self) -> None:
        from .models import PurchaseOrder
        from .purchasing import cancel, mark_ordered, receive

        po = self._po()
        mark_ordered(po)
        assert po.status == PurchaseOrder.Status.ORDERED
        cancel(po)
        try:
            receive(po, {})
            raise AssertionError("cancelled order must not be received")
        except ValueError:
            pass
        self.papa.refresh_from_db()
        assert stock_of(self.papa, self.branch) == self.D("10")

    def test_create_form_suggests_low_stock_and_creates_order(self) -> None:
        from .models import PurchaseOrder

        page = self.client.get(reverse("purchase_list"))
        assert page.context["suggested"] == 1
        response = self.client.post(
            reverse("purchase_list"),
            {
                "supplier": self.supplier.pk,
                "item_0": self.papa.pk,
                "qty_0": "30",
                "cost_0": "4200",
            },
        )
        po = PurchaseOrder.objects.get()
        assert response["Location"] == reverse("purchase_detail", args=[po.pk])
        assert po.lines.get().quantity == self.D("30")

    def test_whatsapp_link_and_tenant_isolation(self) -> None:
        from gourmet.apps.accounts.models import Role, Tenant, User

        po = self._po()
        response = self.client.post(reverse("purchase_whatsapp", args=[po.pk]))
        assert response["Location"].startswith("https://wa.me/573005556677?text=")
        assert "Papa" in response["Location"]
        other = Tenant.objects.create(name="Otra", slug="otra")
        admin2 = User.objects.create_user(
            email="a2@test.com",
            password="admin1234",
            tenant=other,
            is_staff=True,
            role=Role.objects.create(tenant=other, name="admin"),
        )
        self.client.force_login(admin2)
        assert (
            self.client.get(reverse("purchase_detail", args=[po.pk])).status_code == 404
        )
        assert (
            self.client.get(
                reverse("supplier_detail", args=[self.supplier.pk])
            ).status_code
            == 404
        )


class PayablesTests(PurchasingTests):
    def test_received_purchase_creates_debt_with_due_date(self) -> None:
        from datetime import timedelta

        from django.utils import timezone

        from .payables import balance, payables, register_payment
        from .purchasing import receive

        self.supplier.payment_terms_days = 15
        self.supplier.save()
        po = self._po(qty="10", cost="5000")
        receive(po, {})
        po.refresh_from_db()
        assert po.due_date == timezone.localdate() + timedelta(days=15)
        assert balance(self.supplier) == self.D("50000.00")
        rows = payables(type(self.supplier).objects.all())
        assert rows[0]["due"] == po.due_date
        register_payment(self.supplier, self.D("20000"), "transfer", "T1", self.admin)
        assert balance(self.supplier) == self.D("30000.00")
        try:
            register_payment(self.supplier, self.D("40000"), "cash", "", self.admin)
            raise AssertionError("overpayment accepted")
        except ValueError:
            pass

    def test_supplier_payment_view(self) -> None:
        from .purchasing import receive

        receive(self._po(qty="2", cost="5000"), {})
        self.client.post(
            reverse("supplier_payment", args=[self.supplier.pk]),
            {"amount": "10000", "method": "cash"},
        )
        page = self.client.get(reverse("supplier_detail", args=[self.supplier.pk]))
        assert page.context["balance"] == self.D("0")
