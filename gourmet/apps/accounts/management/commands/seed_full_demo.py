from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from gourmet.apps.accounts.management.demo_guard import refuse_in_production
from gourmet.apps.accounts.models import Role, Tenant
from gourmet.apps.accounts.tenancy import ensure_tenant_modules
from gourmet.apps.inventory.models import (
    InventoryItem,
    InventoryMovement,
    ProductRecipe,
)
from gourmet.apps.inventory.stock import branch_for, set_levels
from gourmet.apps.jukebox.models import JukeboxQueueItem
from gourmet.apps.menu.models import (
    Category,
    OptionGroup,
    OptionValue,
    Product,
    ProductOptionGroup,
    ProductTag,
)
from gourmet.apps.orders.models import (
    BillSplit,
    DailyClose,
    Invoice,
    Order,
    OrderItem,
    Payment,
)
from gourmet.apps.reservations.models import Reservation
from gourmet.apps.tables.models import Table, TableLayout, TableLayoutItem

User = get_user_model()

SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    '<circle cx="5" cy="5" r="4" fill="#2c7"/></svg>'
)


class Command(BaseCommand):
    help = "Seed full mock data for platform + multiple tenants"

    def handle(self, *args, **options):
        refuse_in_production()
        self._platform()
        for spec in self._tenant_specs():
            self._seed_tenant(spec)
        self.stdout.write(self.style.SUCCESS("Full demo seed complete"))

    def _platform(self):
        u, _ = User.objects.get_or_create(
            email="platform@demo.test",
            defaults={"name": "Platform", "is_staff": True, "is_superuser": True},
        )
        u.name = "Platform Superadmin"
        u.is_staff = True
        u.is_superuser = True
        u.tenant = None
        u.set_password("Admin1234!")
        u.save()
        self.stdout.write("platform@demo.test / Admin1234!")

    def _tenant_specs(self):
        return [
            {
                "slug": "pizzeria",
                "name": "Pizzeria Don Luigi",
                "domain": "pizzeria.localhost",
                "nit": "900111-1",
                "cats": [("Pizzas", 1), ("Bebidas", 2), ("Postres", 3)],
                "products": [
                    ("Pizzas", "Pizza Margarita", 28000, "INC_8", True),
                    ("Pizzas", "Pizza Pepperoni", 32000, "INC_8", True),
                    ("Bebidas", "Gaseosa", 5000, "IVA_19", False),
                    ("Bebidas", "Agua", 3000, "IVA_19", False),
                    ("Postres", "Tiramisu", 12000, "INC_8", False),
                ],
            },
            {
                "slug": "burger",
                "name": "Burger House",
                "domain": "burger.localhost",
                "nit": "900222-2",
                "cats": [("Burgers", 1), ("Acompañamientos", 2), ("Bebidas", 3)],
                "products": [
                    ("Burgers", "Burger Clásica", 24000, "INC_8", True),
                    ("Burgers", "Burger BBQ", 27000, "INC_8", True),
                    ("Acompañamientos", "Papas Fritas", 9000, "INC_8", True),
                    ("Bebidas", "Limonada", 7000, "EXENTO", False),
                ],
            },
            {
                "slug": "cafe",
                "name": "Café Central",
                "domain": "cafe.localhost",
                "nit": "900333-3",
                "cats": [("Cafés", 1), ("Pastelería", 2), ("Fríos", 3)],
                "products": [
                    ("Cafés", "Americano", 6000, "EXENTO", False),
                    ("Cafés", "Capuccino", 8500, "EXENTO", False),
                    ("Pastelería", "Croissant", 7500, "INC_8", False),
                    ("Fríos", "Iced Latte", 9500, "EXENTO", False),
                ],
            },
        ]

    def _seed_tenant(self, spec):
        tenant, _ = Tenant.objects.get_or_create(
            slug=spec["slug"], defaults={"name": spec["name"]}
        )
        tenant.name = spec["name"]
        tenant.domain = spec["domain"]
        tenant.business_name = spec["name"]
        tenant.business_nit = spec["nit"]
        tenant.is_active = True
        tenant.auto_close_minutes = 30
        tenant.save()
        ensure_tenant_modules(tenant)

        roles = {}
        for r in ("admin", "waiter", "kitchen"):
            role, _ = Role.objects.get_or_create(
                tenant=tenant, name=r, defaults={"description": r.title()}
            )
            roles[r] = role

        users = {}
        creds = [
            ("admin", spec["slug"], "Admin1234!"),
            ("waiter", spec["slug"], "Waiter1234!"),
            ("kitchen", spec["slug"], "Kitchen1234!"),
        ]
        for role_name, slug, pw in creds:
            email = f"{role_name}@{slug}.test"
            u, _ = User.objects.get_or_create(
                email=email,
                defaults={
                    "name": role_name.title(),
                    "tenant": tenant,
                    "role": roles[role_name],
                    "is_staff": True,
                },
            )
            u.tenant = tenant
            u.role = roles[role_name]
            u.is_staff = True
            u.is_superuser = False
            u.is_active = True
            u.set_password(pw)
            u.save()
            users[role_name] = u

        cats = {}
        for name, sort in spec["cats"]:
            c, _ = Category.objects.get_or_create(
                tenant=tenant,
                name=name,
                defaults={"sort_order": sort, "is_active": True},
            )
            c.tenant = tenant
            c.sort_order = sort
            c.is_active = True
            c.save()
            cats[name] = c

        tag, _ = ProductTag.objects.get_or_create(
            tenant=tenant,
            slug=f"nuevo-{spec['slug']}",
            defaults={"name": "Nuevo", "color": "#22aa66"},
        )
        tag.tenant = tenant
        tag.name = "Nuevo"
        if not tag.icon:
            tag.icon.save(
                f"nuevo-{spec['slug']}.svg", ContentFile(SVG.encode()), save=False
            )
        tag.save()

        products = {}
        for cat_name, name, price, tax, prep in spec["products"]:
            p, _ = Product.objects.get_or_create(
                tenant=tenant,
                name=name,
                defaults={
                    "category": cats[cat_name],
                    "price": Decimal(price),
                    "tax_type": tax,
                },
            )
            p.tenant = tenant
            p.category = cats[cat_name]
            p.price = Decimal(price)
            p.tax_type = tax
            p.is_available = True
            p.requires_preparation = prep
            p.save()
            p.tags.add(tag)
            products[name] = p

        # option group on first product
        first = list(products.values())[0]
        og, _ = OptionGroup.objects.get_or_create(
            tenant=tenant,
            name=f"Tamaño {spec['slug']}",
            defaults={
                "selection_type": OptionGroup.SelectionType.SINGLE,
                "min_selections": 1,
                "max_selections": 1,
            },
        )
        og.tenant = tenant
        og.save()
        for i, (n, delta) in enumerate([("Normal", "0"), ("Grande", "3000")]):
            OptionValue.objects.get_or_create(
                group=og,
                name=n,
                defaults={
                    "price_delta": Decimal(delta),
                    "sort_order": i,
                    "is_available": True,
                },
            )
        ProductOptionGroup.objects.get_or_create(
            product=first,
            option_group=og,
            defaults={"is_required": True, "sort_order": 1},
        )

        tables = {}
        for _i, (code, cap, st) in enumerate(
            [
                ("M1", 2, Table.Status.AVAILABLE),
                ("M2", 4, Table.Status.OCCUPIED),
                ("M3", 4, Table.Status.AVAILABLE),
                ("M4", 6, Table.Status.RESERVED),
            ]
        ):
            t, _ = Table.objects.get_or_create(
                tenant=tenant,
                code=code,
                defaults={"capacity": cap, "status": st, "is_active": True},
            )
            t.tenant = tenant
            t.capacity = cap
            t.status = st
            t.is_active = True
            t.assigned_waiter = users["waiter"]
            t.save()
            tables[code] = t

        layout, _ = TableLayout.objects.get_or_create(
            tenant=tenant,
            name="Principal",
            defaults={"width": 800, "height": 500, "is_active": True},
        )
        layout.tenant = tenant
        layout.save()
        for idx, code in enumerate(["M1", "M2", "M3", "M4"]):
            TableLayoutItem.objects.update_or_create(
                layout=layout,
                table=tables[code],
                defaults={
                    "pos_x": 40 + idx * 150,
                    "pos_y": 40 + (idx % 2) * 120,
                    "shape": "square",
                },
            )

        inv_items = {}
        for name, unit, stock, min_s, cost in [
            ("Insumo A", "kg", "50", "5", "2000"),
            ("Insumo B", "unidad", "100", "10", "500"),
        ]:
            inv, _ = InventoryItem.objects.get_or_create(
                tenant=tenant,
                name=name,
                defaults={"unit": unit, "cost_price": Decimal(cost)},
            )
            inv.tenant = tenant
            inv.cost_price = Decimal(cost)
            inv.save()
            set_levels(
                inv,
                branch_for(tenant),
                stock=Decimal(stock),
                min_stock=Decimal(min_s),
            )
            inv_items[name] = inv
        ProductRecipe.objects.get_or_create(
            product=first,
            item=inv_items["Insumo A"],
            defaults={"quantity": Decimal("0.5")},
        )
        InventoryMovement.objects.get_or_create(
            item=inv_items["Insumo A"],
            reference=f"[DEMO-{tenant.slug}] entrada",
            defaults={"type": InventoryMovement.Type.IN, "quantity": Decimal("5")},
        )

        demo_orders = Order.objects.filter(tenant=tenant, notes__contains="[DEMO]")
        Invoice.objects.filter(order__in=demo_orders).delete()
        demo_orders.delete()
        now = timezone.now()

        # paid closed order
        o1 = Order.objects.create(
            tenant=tenant,
            table=tables["M1"],
            customer_name="Cliente Pagado",
            status=Order.Status.CLOSED,
            notes="[DEMO] cerrada",
            closed_at=now - timedelta(hours=2),
        )
        OrderItem.objects.create(
            order=o1,
            product=first,
            product_name=first.name,
            product_price=first.price,
            quantity=2,
            status=OrderItem.Status.SERVED,
            tax_rate=Decimal("0.08"),
        )
        o1.subtotal = first.price * 2
        o1.total = (o1.subtotal * Decimal("1.08")).quantize(Decimal("0.01"))
        o1.save()
        Payment.objects.create(
            order=o1, amount=o1.total, method=Payment.Method.CASH, tip=Decimal("1000")
        )
        DailyClose.objects.get_or_create(
            tenant=tenant,
            total_sales=o1.total,
            defaults={
                "closed_by": users["admin"],
                "total_cash": o1.total,
                "cash_opening": Decimal("50000"),
                "cash_counted": o1.total + Decimal("50000"),
            },
        )

        # open order in kitchen
        o2 = Order.objects.create(
            tenant=tenant,
            table=tables["M2"],
            customer_name="Cliente Cocina",
            status=Order.Status.OPEN,
            notes="[DEMO] abierta",
        )
        OrderItem.objects.create(
            order=o2,
            product=first,
            product_name=first.name,
            product_price=first.price,
            quantity=1,
            status=OrderItem.Status.PREPARING,
            tax_rate=Decimal("0.08"),
            started_at=now - timedelta(minutes=10),
        )
        OrderItem.objects.create(
            order=o2,
            product=list(products.values())[-1],
            product_name=list(products.values())[-1].name,
            product_price=list(products.values())[-1].price,
            quantity=1,
            status=OrderItem.Status.PENDING,
            tax_rate=Decimal("0"),
        )
        o2.subtotal = sum(i.product_price * i.quantity for i in o2.items.all())
        o2.total = (o2.subtotal * Decimal("1.08")).quantize(Decimal("0.01"))
        o2.save()

        # split order
        o3 = Order.objects.create(
            tenant=tenant,
            table=tables["M3"],
            customer_name="Cliente Split",
            status=Order.Status.OPEN,
            notes="[DEMO] split",
        )
        OrderItem.objects.create(
            order=o3,
            product=first,
            product_name=first.name,
            product_price=first.price,
            quantity=2,
            status=OrderItem.Status.SERVED,
            tax_rate=Decimal("0.08"),
        )
        o3.subtotal = first.price * 2
        o3.total = (o3.subtotal * Decimal("1.08")).quantize(Decimal("0.01"))
        o3.save()
        BillSplit.objects.create(
            order=o3,
            label="Persona 1",
            method=BillSplit.Method.BY_ITEMS,
            amount=o3.total / 2,
        )
        BillSplit.objects.create(
            order=o3,
            label="Persona 2",
            method=BillSplit.Method.BY_ITEMS,
            amount=o3.total / 2,
        )

        Reservation.objects.get_or_create(
            tenant=tenant,
            customer_name="Reserva Demo",
            reserved_for=now + timedelta(days=1),
            defaults={
                "table": tables["M4"],
                "party_size": 4,
                "status": Reservation.Status.CONFIRMED,
                "notes": "[DEMO]",
            },
        )
        JukeboxQueueItem.objects.get_or_create(
            tenant=tenant,
            video_id=f"demo-{tenant.slug}-1",
            defaults={
                "title": "Demo Song",
                "artist": "Demo Artist",
                "status": JukeboxQueueItem.Status.QUEUED,
                "sort_order": 1,
            },
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"{tenant.slug}: admin@{tenant.slug}.test/Admin1234! "
                f"waiter@{tenant.slug}.test/Waiter1234! "
                f"kitchen@{tenant.slug}.test/Kitchen1234!"
            )
        )
