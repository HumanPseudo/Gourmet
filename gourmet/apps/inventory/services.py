from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404

from gourmet.apps.menu.models import Product

from . import stock as levels
from .models import InventoryItem, InventoryMovement, ProductRecipe


class InventoryService:
    @staticmethod
    def list_items(tenant=None) -> QuerySet[InventoryItem]:
        qs = InventoryItem.objects.all()
        qs = qs.filter(tenant=tenant) if tenant is not None else qs
        return levels.with_stock(qs, levels.branch_for(tenant))

    @staticmethod
    def get_item(item_id: UUID, tenant=None) -> InventoryItem:
        qs = InventoryItem.objects.all()
        if tenant is not None:
            qs = qs.filter(tenant=tenant)
        return get_object_or_404(
            levels.with_stock(qs, levels.branch_for(tenant)), pk=item_id
        )

    @staticmethod
    def create_item(
        name: str,
        unit: str,
        stock: Decimal,
        min_stock: Decimal,
        cost_price: Decimal | None,
        tenant=None,
    ) -> InventoryItem:
        item = InventoryItem.objects.create(
            name=name, unit=unit, cost_price=cost_price, tenant=tenant
        )
        # The quantities given are this branch's; other branches start at 0.
        levels.set_levels(
            item, levels.branch_for(tenant), stock=stock, min_stock=min_stock
        )
        return InventoryService.get_item(item.pk, tenant=tenant)

    @staticmethod
    def update_item(
        item_id: UUID,
        name: str,
        unit: str,
        stock: Decimal,
        min_stock: Decimal,
        cost_price: Decimal | None,
        tenant=None,
    ) -> InventoryItem:
        item = InventoryService.get_item(item_id, tenant=tenant)
        item.name = name
        item.unit = unit
        item.set_cost_price(cost_price)
        item.save()
        levels.set_levels(
            item, levels.branch_for(tenant), stock=stock, min_stock=min_stock
        )
        return InventoryService.get_item(item.pk, tenant=tenant)

    @staticmethod
    def delete_item(item_id: UUID, tenant=None) -> None:
        item = InventoryService.get_item(item_id, tenant=tenant)
        item.delete()

    @staticmethod
    def low_stock_items(tenant=None) -> QuerySet[InventoryItem]:
        qs = InventoryItem.objects.all()
        qs = qs.filter(tenant=tenant) if tenant is not None else qs
        return levels.low_stock(qs, levels.branch_for(tenant))

    @staticmethod
    def list_recipes(tenant=None) -> QuerySet[ProductRecipe]:
        qs = ProductRecipe.objects.select_related("product", "item").all()
        return qs.filter(product__tenant=tenant) if tenant is not None else qs

    @staticmethod
    def get_recipe(recipe_id: UUID, tenant=None) -> ProductRecipe:
        qs = ProductRecipe.objects.select_related("product", "item")
        if tenant is not None:
            qs = qs.filter(product__tenant=tenant)
        return get_object_or_404(qs, pk=recipe_id)

    @staticmethod
    def create_recipe(
        product_id: UUID, item_id: UUID, quantity: Decimal, tenant=None
    ) -> ProductRecipe:
        pqs = Product.objects.all()
        iqs = InventoryItem.objects.all()
        if tenant is not None:
            pqs = pqs.filter(tenant=tenant)
            iqs = iqs.filter(tenant=tenant)
        product = get_object_or_404(pqs, pk=product_id)
        item = get_object_or_404(iqs, pk=item_id)
        return ProductRecipe.objects.create(
            product=product, item=item, quantity=quantity
        )

    @staticmethod
    def delete_recipe(recipe_id: UUID, tenant=None) -> None:
        recipe = InventoryService.get_recipe(recipe_id, tenant=tenant)
        recipe.delete()

    @staticmethod
    def list_movements(
        item_id: UUID | None = None,
        tenant=None,
    ) -> QuerySet[InventoryMovement]:
        qs = InventoryMovement.objects.select_related("item").all()
        if tenant is not None:
            qs = qs.filter(item__tenant=tenant)
        if item_id:
            qs = qs.filter(item_id=item_id)
        return qs
