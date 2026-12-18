from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from gourmet.apps.accounts.management.demo_guard import refuse_in_production
from gourmet.apps.accounts.models import Role, Tenant
from gourmet.apps.accounts.tenancy import ensure_tenant_modules
from gourmet.apps.inventory.models import InventoryItem, ProductRecipe
from gourmet.apps.inventory.stock import branch_for, set_levels
from gourmet.apps.menu.models import Category, Product
from gourmet.apps.orders.models import Invoice, Order, OrderItem
from gourmet.apps.orders.services import OrderService
from gourmet.apps.reservations.models import Reservation
from gourmet.apps.tables.models import Table, TableLayout, TableLayoutItem

User = get_user_model()


TENANTS = [
    {
        "slug": "pizzeria",
        "name": "Pizzeria Don Luigi",
        "domain": "pizzeria.localhost",
        "admin_email": "admin@pizzeria.test",
        "admin_password": "Admin1234!",
        "categories": [("Pizzas", 1), ("Bebidas", 2)],
        "products": [
            ("Pizzas", "Pizza Margarita", 28000, "INC_8"),
            ("Pizzas", "Pizza Pepperoni", 32000, "INC_8"),
            ("Bebidas", "Gaseosa", 5000, "IVA_19"),
        ],
    },
    {
        "slug": "burger",
        "name": "Burger House",
        "domain": "burger.localhost",
        "admin_email": "admin@burger.test",
        "admin_password": "Admin1234!",
        "categories": [("Hamburguesas", 1), ("Bebidas", 2)],
        "products": [
            ("Hamburguesas", "Burger Clásica", 24000, "INC_8"),
            ("Hamburguesas", "Burger BBQ", 27000, "INC_8"),
            ("Bebidas", "Limonada", 7000, "EXENTO"),
        ],
    },
]


class Command(BaseCommand):
    help = "Seed multi-tenant demo data (platform superadmin + 2 tenants)"

    def handle(self, *args, **options):
        refuse_in_production()
        platform, _ = User.objects.get_or_create(
            email="platform@demo.test",
            defaults={
                "name": "Platform Superadmin",
                "is_staff": True,
                "is_superuser": True,
            },
        )
        platform.name = "Platform Superadmin"
        platform.is_staff = True
        platform.is_superuser = True
        platform.tenant = None
        platform.set_password("Admin1234!")
        platform.save()
        self.stdout.write(
            self.style.SUCCESS("Platform superadmin: platform@demo.test / Admin1234!")
        )

        for spec in TENANTS:
            tenant, _ = Tenant.objects.get_or_create(
                slug=spec["slug"],
                defaults={
                    "name": spec["name"],
                    "domain": spec["domain"],
                    "business_name": spec["name"],
                    "business_nit": f"NIT-{spec['slug']}",
                    "auto_close_minutes": 30,
                },
            )
            tenant.name = spec["name"]
            tenant.domain = spec["domain"]
            tenant.business_name = spec["name"]
            tenant.is_active = True
            tenant.save()
            ensure_tenant_modules(tenant)

            roles = {}
            for r in ("admin", "waiter", "kitchen"):
                role, _ = Role.objects.get_or_create(
                    tenant=tenant, name=r, defaults={"description": r.title()}
                )
                roles[r] = role

            admin, _ = User.objects.get_or_create(
                email=spec["admin_email"],
                defaults={
                    "name": f"Admin {tenant.name}",
                    "tenant": tenant,
                    "role": roles["admin"],
                    "is_staff": True,
                },
            )
            admin.tenant = tenant
            admin.role = roles["admin"]
            admin.is_staff = True
            admin.is_superuser = False
            admin.set_password(spec["admin_password"])
            admin.save()

            waiter, _ = User.objects.get_or_create(
                email=f"waiter@{spec['slug']}.test",
                defaults={
                    "name": "Mesero",
                    "tenant": tenant,
                    "role": roles["waiter"],
                    "is_staff": True,
                },
            )
            waiter.tenant = tenant
            waiter.role = roles["waiter"]
            waiter.is_staff = True
            waiter.set_password("Waiter1234!")
            waiter.save()

            kitchen, _ = User.objects.get_or_create(
                email=f"kitchen@{spec['slug']}.test",
                defaults={
                    "name": "Cocina",
                    "tenant": tenant,
                    "role": roles["kitchen"],
                    "is_staff": True,
                },
            )
            kitchen.tenant = tenant
            kitchen.role = roles["kitchen"]
            kitchen.is_staff = True
            kitchen.set_password("Kitchen1234!")
            kitchen.save()

            categories = {}
            for name, sort in spec["categories"]:
                c, _ = Category.objects.get_or_create(
                    tenant=tenant,
                    name=name,
                    defaults={"sort_order": sort, "is_active": True},
                )
                c.tenant = tenant
                c.save()
                categories[name] = c

            products = {}
            for cat_name, name, price, tax in spec["products"]:
                p, _ = Product.objects.get_or_create(
                    tenant=tenant,
                    name=name,
                    defaults={
                        "category": categories[cat_name],
                        "price": Decimal(str(price)),
                        "tax_type": tax,
                        "is_available": True,
                    },
                )
                p.tenant = tenant
                p.category = categories[cat_name]
                p.price = Decimal(str(price))
                p.tax_type = tax
                p.save()
                products[name] = p

            tables = {}
            for code, cap in [("M1", 2), ("M2", 4), ("M3", 4)]:
                t, _ = Table.objects.get_or_create(
                    tenant=tenant,
                    code=code,
                    defaults={"capacity": cap, "is_active": True},
                )
                t.tenant = tenant
                t.capacity = cap
                t.save()
                tables[code] = t

            layout, _ = TableLayout.objects.get_or_create(
                tenant=tenant, name="Salón", defaults={"width": 600, "height": 400}
            )
            layout.tenant = tenant
            layout.save()
            TableLayoutItem.objects.get_or_create(
                layout=layout, table=tables["M1"], defaults={"pos_x": 40, "pos_y": 40}
            )
            TableLayoutItem.objects.get_or_create(
                layout=layout, table=tables["M2"], defaults={"pos_x": 180, "pos_y": 40}
            )

            inv, _ = InventoryItem.objects.get_or_create(
                tenant=tenant,
                name="Insumo base",
                defaults={"unit": "unidad"},
            )
            inv.tenant = tenant
            inv.save()
            set_levels(
                inv,
                branch_for(tenant),
                stock=Decimal("100"),
                min_stock=Decimal("10"),
            )
            first_product = list(products.values())[0]
            ProductRecipe.objects.get_or_create(
                product=first_product, item=inv, defaults={"quantity": Decimal("1")}
            )

            # clean old demo orders for idempotency
            demo_orders = Order.objects.filter(
                tenant=tenant, notes__startswith="[DEMO]"
            )
            Invoice.objects.filter(order__in=demo_orders).delete()
            demo_orders.delete()

            o1 = OrderService.create(
                table_id=tables["M1"].id, notes="[DEMO] pagada", tenant=tenant
            )
            OrderService.add_item(o1.id, first_product.id, 2, "", tenant=tenant)
            o1 = OrderService.checkout(o1.id, tenant=tenant)
            OrderService.pay(o1.id, "cash", o1.total, "", tenant=tenant)
            OrderService.close(o1.id, tenant=tenant)

            o2 = OrderService.create(
                table_id=tables["M2"].id, notes="[DEMO] abierta", tenant=tenant
            )
            OrderService.add_item(o2.id, first_product.id, 1, "", tenant=tenant)
            OrderService.checkout(o2.id, tenant=tenant)
            OrderItem.objects.filter(order=o2).update(status=OrderItem.Status.PREPARING)

            Reservation.objects.get_or_create(
                tenant=tenant,
                customer_name="Cliente Demo",
                reserved_for=timezone.make_aware(
                    datetime.combine(
                        timezone.localdate() + timedelta(days=1),
                        datetime.strptime("19:00", "%H:%M").time(),
                    )
                ),
                defaults={"table": tables["M3"], "party_size": 2, "notes": "[DEMO]"},
            )

            self.stdout.write(
                self.style.SUCCESS(
                    f"Tenant {tenant.slug}: admin {spec['admin_email']} / "
                    f"{spec['admin_password']}, waiter waiter@{spec['slug']}.test / "
                    f"Waiter1234!, kitchen kitchen@{spec['slug']}.test / Kitchen1234!"
                )
            )

        self.stdout.write(self.style.SUCCESS("Multi-tenant demo seed complete"))
