"""Real dish cost: recipe ingredients plus kitchen labor."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.conf import settings

CENT = Decimal("0.01")
# Common restaurant rule of thumb: ingredients ~30 % of the menu price.
FOOD_COST_TARGET = Decimal("0.30")


@dataclass
class DishCost:
    ingredients: Decimal | None  # None: a recipe item has no cost yet
    labor: Decimal
    minutes: int

    @property
    def total(self) -> Decimal | None:
        if self.ingredients is None:
            return None
        return (self.ingredients + self.labor).quantize(CENT)

    @property
    def suggested_price(self) -> Decimal | None:
        if not self.ingredients:
            return None
        return (self.ingredients / FOOD_COST_TARGET).quantize(Decimal("1"))


def labor_rate(tenant: Any) -> Decimal:
    """Employer cost of one kitchen hour for the tenant (0 if no staff).

    Average hourly value of active cooks (all active staff if there are no
    cooks), times the employer load (social security, prestaciones).
    """
    from gourmet.apps.payroll.models import Employee
    from gourmet.apps.payroll.services import hourly_value

    staff = Employee.objects.filter(is_active=True)
    if tenant is not None:
        staff = staff.filter(tenant=tenant)
    cooks = list(staff.filter(position=Employee.Position.COOK)) or list(staff)
    if not cooks:
        return Decimal("0")
    average = sum((hourly_value(e) for e in cooks), Decimal("0")) / len(cooks)
    load = Decimal(str(settings.PAYROLL_LABOR_LOAD))
    return (average * load).quantize(CENT)


def dish_costs(products: list[Any], tenant: Any) -> dict[Any, DishCost]:
    """Cost per unit of each product that has a recipe or labor minutes."""
    from .models import ProductRecipe

    rate = labor_rate(tenant)
    ingredients: dict[Any, Decimal | None] = {}
    recipes = ProductRecipe.objects.filter(product__in=products)
    for r in recipes.select_related("item"):
        so_far = ingredients.get(r.product_id, Decimal("0"))
        if so_far is None or r.item.cost_price is None:
            ingredients[r.product_id] = None
        else:
            ingredients[r.product_id] = so_far + r.quantity * r.item.cost_price
    out: dict[Any, DishCost] = {}
    for p in products:
        if p.pk not in ingredients and not p.prep_minutes:
            continue
        labor = (rate * p.prep_minutes / 60).quantize(CENT)
        ing = ingredients.get(p.pk, Decimal("0"))
        out[p.pk] = DishCost(
            ingredients=None if ing is None else ing.quantize(CENT),
            labor=labor,
            minutes=p.prep_minutes,
        )
    return out
