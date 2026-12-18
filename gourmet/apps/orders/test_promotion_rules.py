"""Buy-X-get-Y and combo promotions: hand-computed cases from the dev-team table."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import TestCase
from django.urls import reverse

from gourmet.apps.accounts.models import Role, Tenant, User
from gourmet.apps.menu.models import Category, Product

from .models import Promotion, PromotionComboItem
from .promotions import discount_for
from .services import OrderService

D = Decimal


def _p(pk: str, cat: str = "comida") -> SimpleNamespace:
    return SimpleNamespace(pk=pk, category_id=cat)


def _line(product: SimpleNamespace, qty: int, unit: str) -> tuple:
    return (SimpleNamespace(product=product, quantity=qty), D(unit) * qty)


BURGER, CHEAP_BURGER, SODA = _p("burger"), _p("mini"), _p("soda", "bebidas")


def _buy_get(**kw) -> Promotion:
    defaults = {"kind": Promotion.Kind.BUY_GET, "value": D("100"), "name": "x"}
    defaults.update(kw)
    return Promotion(**defaults)


@pytest.mark.parametrize(
    ("promo_kw", "lines", "expected"),
    [
        # 2x1 with 3 units: one set, one unit free.
        ({"product_id": "burger"}, [_line(BURGER, 3, "20000")], "20000"),
        # 2x1 with 5 units split over two lines (options/notes): two free.
        (
            {"product_id": "burger"},
            [_line(BURGER, 2, "20000"), _line(BURGER, 3, "20000")],
            "40000",
        ),
        # 3x2 by category with mixed prices: cheapest unit of each set of 3 free.
        (
            {"category_id": "comida", "buy_qty": 2},
            [_line(BURGER, 2, "20000"), _line(CHEAP_BURGER, 1, "12000")],
            "12000",
        ),
        # Second at half price.
        (
            {"product_id": "burger", "value": D("50")},
            [_line(BURGER, 2, "20000")],
            "10000",
        ),
        # Burger gives a free soda (different product).
        (
            {"product_id": "burger", "get_product_id": "soda"},
            [_line(BURGER, 2, "20000"), _line(SODA, 1, "5000")],
            "5000",
        ),
        # Reward missing: nothing.
        (
            {"product_id": "burger", "get_product_id": "soda"},
            [_line(BURGER, 2, "20000")],
            "0",
        ),
        # Not enough units for a set.
        ({"product_id": "burger"}, [_line(BURGER, 1, "20000")], "0"),
        # Reward by category.
        (
            {"category_id": "comida", "get_category_id": "bebidas"},
            [_line(BURGER, 1, "20000"), _line(SODA, 3, "5000")],
            "5000",
        ),
    ],
)
def test_buy_get_discount(promo_kw, lines, expected) -> None:
    assert discount_for(_buy_get(**promo_kw), lines) == D(expected)


class ComboTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        cat = Category.objects.create(tenant=self.tenant, name="C")
        self.burger = Product.objects.create(
            tenant=self.tenant, category=cat, name="Burger", price=D("20000")
        )
        self.fries = Product.objects.create(
            tenant=self.tenant, category=cat, name="Papas", price=D("8000")
        )
        self.combo = Promotion.objects.create(
            tenant=self.tenant,
            name="Combo",
            kind=Promotion.Kind.COMBO,
            value=D("24000"),
        )
        PromotionComboItem.objects.create(promotion=self.combo, product=self.burger)
        PromotionComboItem.objects.create(promotion=self.combo, product=self.fries)

    def _lines(self, burgers: int, fries: int) -> list[tuple]:
        return [
            (
                SimpleNamespace(product=self.burger, quantity=burgers),
                D("20000") * burgers,
            ),
            (SimpleNamespace(product=self.fries, quantity=fries), D("8000") * fries),
        ]

    def test_exact_combo(self) -> None:
        assert discount_for(self.combo, self._lines(1, 1)) == D("4000")

    def test_two_combos_and_a_leftover(self) -> None:
        assert discount_for(self.combo, self._lines(3, 2)) == D("8000")

    def test_incomplete_combo(self) -> None:
        assert discount_for(self.combo, self._lines(2, 0)) == D("0")

    def test_combo_pricier_than_parts_gives_nothing(self) -> None:
        self.combo.value = D("30000")
        assert discount_for(self.combo, self._lines(1, 1)) == D("0")

    def test_checkout_applies_combo_and_spreads_tax(self) -> None:
        order = OrderService.create(table_id=None, tenant=self.tenant)
        OrderService.add_item(order.pk, self.burger.pk, 1, "")
        OrderService.add_item(order.pk, self.fries.pk, 1, "")
        order = OrderService.checkout(order.pk)
        assert order.promotion == self.combo
        assert order.subtotal == D("24000.00")
        # Default tax INC 8 % on the discounted base, not on the full price.
        assert order.total == D("25920.00")

    def test_largest_promotion_wins(self) -> None:
        Promotion.objects.create(
            tenant=self.tenant,
            name="2x1 burger",
            kind=Promotion.Kind.BUY_GET,
            value=D("100"),
            product=self.burger,
        )
        order = OrderService.create(table_id=None, tenant=self.tenant)
        OrderService.add_item(order.pk, self.burger.pk, 2, "")
        OrderService.add_item(order.pk, self.fries.pk, 1, "")
        order = OrderService.checkout(order.pk)
        assert order.promotion is not None and order.promotion.name == "2x1 burger"
        assert order.subtotal == D("28000.00")


class PromotionFormTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.other = Tenant.objects.create(name="Otra", slug="otra")
        cat = Category.objects.create(tenant=self.tenant, name="C")
        self.burger = Product.objects.create(
            tenant=self.tenant, category=cat, name="Burger", price=D("20000")
        )
        other_cat = Category.objects.create(tenant=self.other, name="X")
        self.foreign = Product.objects.create(
            tenant=self.other, category=other_cat, name="Ajeno", price=D("1000")
        )
        admin = User.objects.create_user(
            email="a@casa.test",
            password="x",
            tenant=self.tenant,
            role=Role.objects.create(tenant=self.tenant, name="admin"),
            is_staff=True,
        )
        self.client.force_login(admin)

    def test_creates_two_for_one(self) -> None:
        self.client.post(
            reverse("promotion_list"),
            {
                "name": "2x1",
                "kind": "buy_get",
                "value": "100",
                "product": str(self.burger.pk),
                "buy_qty": "1",
                "get_qty": "1",
            },
        )
        promo = Promotion.objects.get(name="2x1")
        assert promo.tenant == self.tenant and promo.product == self.burger
        assert "gratis" in promo.summary
        page = self.client.get(reverse("promotion_list")).content.decode()
        assert "Compra 1 Burger, lleva 1 igual gratis" in page

    def test_creates_combo(self) -> None:
        self.client.post(
            reverse("promotion_list"),
            {
                "name": "Combo",
                "kind": "combo",
                "value": "24000",
                "combo_product_1": str(self.burger.pk),
                "combo_qty_1": "2",
            },
        )
        item = Promotion.objects.get(name="Combo").combo_items.get()
        assert item.product == self.burger and item.quantity == 2

    def test_rejects_other_tenant_product_and_empty_combo(self) -> None:
        url = reverse("promotion_list")
        self.client.post(
            url,
            {
                "name": "Mala",
                "kind": "buy_get",
                "value": "100",
                "product": str(self.foreign.pk),
            },
        )
        self.client.post(url, {"name": "Vacío", "kind": "combo", "value": "1000"})
        self.client.post(
            url,
            {
                "name": "Combo ajeno",
                "kind": "combo",
                "value": "1000",
                "combo_product_1": str(self.foreign.pk),
            },
        )
        assert not Promotion.objects.exists()
