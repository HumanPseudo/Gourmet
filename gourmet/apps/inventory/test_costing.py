from __future__ import annotations

from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from gourmet.apps.accounts.models import Role, Tenant, User
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.payroll.models import Employee

from .costing import dish_costs, labor_rate
from .models import InventoryItem, ProductRecipe


@override_settings(PAYROLL_LABOR_LOAD=1.5)
class DishCostTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.cat = Category.objects.create(tenant=self.tenant, name="Sopas")
        self.ajiaco = Product.objects.create(
            tenant=self.tenant,
            category=self.cat,
            name="Ajiaco",
            price=Decimal("20000"),
            prep_minutes=30,
        )
        papa = InventoryItem.objects.create(
            tenant=self.tenant, name="Papa", unit="kg", cost_price=Decimal("4000")
        )
        ProductRecipe.objects.create(
            product=self.ajiaco, item=papa, quantity=Decimal("0.5")
        )

    def _employee(self, position: str, hourly: str, tenant=None) -> Employee:
        return Employee.objects.create(
            tenant=tenant or self.tenant,
            name=position,
            position=position,
            hourly_rate=Decimal(hourly),
        )

    def test_labor_rate_uses_cooks_with_employer_load(self) -> None:
        assert labor_rate(self.tenant) == Decimal("0")
        self._employee(Employee.Position.WAITER, "5000")
        # no cooks yet: average of all active staff
        assert labor_rate(self.tenant) == Decimal("7500.00")
        self._employee(Employee.Position.COOK, "10000")
        self._employee(Employee.Position.COOK, "12000")
        other = Tenant.objects.create(name="Otra", slug="otra")
        self._employee(Employee.Position.COOK, "90000", tenant=other)
        assert labor_rate(self.tenant) == Decimal("16500.00")  # 11000 x 1.5

    def test_dish_cost_adds_labor_minutes(self) -> None:
        self._employee(Employee.Position.COOK, "10000")
        dish = dish_costs([self.ajiaco], self.tenant)[self.ajiaco.pk]
        assert dish.ingredients == Decimal("2000.00")
        assert dish.labor == Decimal("7500.00")  # 15000/h x 30 min
        assert dish.total == Decimal("9500.00")
        assert dish.suggested_price == Decimal("6667")

    def test_incomplete_recipe_has_no_total(self) -> None:
        sal = InventoryItem.objects.create(tenant=self.tenant, name="Sal", unit="kg")
        ProductRecipe.objects.create(
            product=self.ajiaco, item=sal, quantity=Decimal("0.01")
        )
        dish = dish_costs([self.ajiaco], self.tenant)[self.ajiaco.pk]
        assert dish.ingredients is None
        assert dish.total is None

    def test_products_without_recipe_or_minutes_are_skipped(self) -> None:
        jugo = Product.objects.create(
            tenant=self.tenant, category=self.cat, name="Jugo", price=Decimal("5000")
        )
        assert jugo.pk not in dish_costs([jugo], self.tenant)
        jugo.prep_minutes = 6
        self._employee(Employee.Position.COOK, "10000")
        dish = dish_costs([jugo], self.tenant)[jugo.pk]
        assert dish.ingredients == Decimal("0.00")
        assert dish.total == Decimal("1500.00")
        assert dish.suggested_price is None

    def test_recipes_page_sets_minutes_only_for_own_products(self) -> None:
        admin = User.objects.create_user(
            email="a@test.com",
            password="admin1234",
            tenant=self.tenant,
            is_staff=True,
            role=Role.objects.create(tenant=self.tenant, name="admin"),
        )
        self.client.force_login(admin)
        url = reverse("recipe_list")
        response = self.client.post(
            url, {"product": self.ajiaco.pk, "prep_minutes": 45}
        )
        assert response.status_code == 302
        self.ajiaco.refresh_from_db()
        assert self.ajiaco.prep_minutes == 45

        self.client.post(url, {"product": self.ajiaco.pk, "prep_minutes": "999"})
        self.ajiaco.refresh_from_db()
        assert self.ajiaco.prep_minutes == 45

        other = Tenant.objects.create(name="Otra", slug="otra")
        foreign = Product.objects.create(
            tenant=other,
            category=Category.objects.create(tenant=other, name="C"),
            name="X",
            price=Decimal("1"),
        )
        response = self.client.post(url, {"product": foreign.pk, "prep_minutes": 5})
        assert response.status_code == 404
        foreign.refresh_from_db()
        assert foreign.prep_minutes == 0

        self._employee(Employee.Position.COOK, "10000")
        ctx = self.client.get(url).context
        row = next(r for r in ctx["rows"] if r["product"] == self.ajiaco)
        # 2000 ingredients + 11250 labor (45 min) on a 20000 price
        assert row["cost"].total == Decimal("13250.00")
        assert row["margin"] == Decimal("33.8")
        assert ctx["labor_rate"] == Decimal("15000.00")
