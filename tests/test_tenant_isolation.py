"""Tenant leak sweep: a staff admin of tenant B must never read or change tenant A.

Walks every URL pattern instead of listing endpoints by hand, so a new view
with an object id in its path is covered automatically. If a new path kwarg
appears, ``test_every_path_kwarg_is_mapped`` fails until it is added to
``OBJECT_KWARGS``.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.apps import apps
from django.forms.models import model_to_dict
from django.test import Client, TestCase
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone

from gourmet.apps.accounts.models import AuthToken, Branch, Role, Tenant, User
from gourmet.apps.accounts.tenancy import ensure_tenant_modules
from gourmet.apps.customers.models import Customer
from gourmet.apps.inventory.models import (
    InventoryItem,
    ProductRecipe,
    PurchaseOrder,
    Supplier,
    WasteReason,
)
from gourmet.apps.inventory.stock import branch_for, set_levels
from gourmet.apps.menu.models import Category, CategoryAvailabilityRule, Product
from gourmet.apps.orders.models import BillSplit, Promotion
from gourmet.apps.orders.services import OrderService
from gourmet.apps.payroll.models import Employee, TimeEntry
from gourmet.apps.reservations.models import Reservation
from gourmet.apps.tables.models import Table, TableLayout

MARK = "LEAKMARK"

# Paths that are not tenant data or are public by design.
SKIP_PREFIXES = ("gourmet-admin/", "admin/", "-/", "media/", "api/docs", "api/openapi")
# Public QR menu resolves tenant from the table code itself.
SKIP_PUBLIC = ("menu/mesa/", "reservar/", "pedir/", "cola/")  # table/slug/token
# Platform views are superuser-only; a tenant admin must be refused outright.
PLATFORM_PREFIXES = ("accounts/platform/", "api/platform/")

# path kwarg -> attribute on the fixture holding tenant A's object
OBJECT_KWARGS = {
    "order_id": "order",
    "item_id": "order_item",
    "product_id": "product",
    "customer_id": "customer",
    "promotion_id": "promotion",
    "employee_id": "employee",
    "entry_id": "time_entry",
    "supplier_id": "supplier",
    "po_id": "purchase",
    "reservation_id": "reservation",
    "layout_id": "layout",
    "table_id": "table",
    "category_id": "category",
    "role_id": "role",
    "user_id": "user",
    "split_id": "split",
    "recipe_id": "recipe",
    "tenant_id": "tenant",
    "reason_id": "waste_reason",
    "rule_id": "menu_rule",
    "branch_id": "branch",
}
# kwargs with fixed values (not object ids)
LITERAL_KWARGS = {"action": "cancel", "module": "orders", "table_code": "M1"}
# inventory item id collides with order item id name in some routes
INVENTORY_ITEM_ROUTES = ("pos/inventory/", "api/inventory/")
# Jukebox is a device integration, not tenant rows; QR generator only encodes a URL.
JUKEBOX_ROUTES = ("api/jukebox/", "pos/qr/generate/")

REFUSED = {401, 403, 404, 405}
KWARG_RE = re.compile(r"<(?:\w+:)?(\w+)>")


def _walk(patterns: list[Any], prefix: str = "") -> list[str]:
    out: list[str] = []
    for p in patterns:
        if isinstance(p, URLResolver):
            out += _walk(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            out.append(prefix + str(p.pattern))
    return out


def tenant_routes() -> list[str]:
    routes = []
    for route in _walk(get_resolver().url_patterns):
        if route.startswith("^") or "(?P" in route:
            continue
        if route.startswith(SKIP_PREFIXES + SKIP_PUBLIC):
            continue
        routes.append(route)
    return sorted(set(routes))


def _snapshot(objs: list[Any]) -> dict[str, Any]:
    snap = {}
    for obj in objs:
        model = type(obj)
        row = model.objects.filter(pk=obj.pk).first()
        snap[f"{model._meta.label}:{obj.pk}"] = (
            None if row is None else model_to_dict(row)
        )
    return snap


class TenantLeakSweepTests(TestCase):
    tenant: Any
    other: Any
    role: Any
    user: Any
    intruder: Any
    waste_reason: Any
    branch: Any
    menu_rule: Any
    category: Any
    product: Any
    table: Any
    layout: Any
    customer: Any
    order: Any
    order_item: Any
    split: Any
    promotion: Any
    inventory_item: Any
    recipe: Any
    supplier: Any
    purchase: Any
    employee: Any
    time_entry: Any
    reservation: Any

    @classmethod
    def setUpTestData(cls) -> None:
        cls.tenant = Tenant.objects.create(name=f"{MARK} A", slug="leak-a")
        cls.other = Tenant.objects.create(name="Intruso B", slug="leak-b")
        for t in (cls.tenant, cls.other):
            ensure_tenant_modules(t)

        a = cls.tenant
        cls.branch = Branch.objects.get(tenant=a)
        cls.branch.name = f"{MARK} sucursal"
        cls.branch.save()
        cls.role = Role.objects.create(tenant=a, name="admin")
        cls.user = User.objects.create_user(
            email="owner@a.test",
            password="x",
            name=f"{MARK} owner",
            tenant=a,
            role=cls.role,
            is_staff=True,
        )
        cls.category = Category.objects.create(tenant=a, name=f"{MARK} cat")
        cls.product = Product.objects.create(
            tenant=a,
            category=cls.category,
            name=f"{MARK} plato",
            price=Decimal("10000"),
        )
        cls.table = Table.objects.create(tenant=a, code="M1", capacity=4)
        cls.layout = TableLayout.objects.create(
            tenant=a, name=f"{MARK} salon", width=400, height=300
        )
        cls.customer = Customer.objects.create(
            tenant=a, name=f"{MARK} cliente", phone="3000000001"
        )
        cls.order = OrderService.create(
            table_id=cls.table.pk, tenant=a, customer_name=f"{MARK} orden"
        )
        cls.order_item = OrderService.add_item(cls.order.pk, cls.product.pk, 2, MARK)
        cls.split = BillSplit.objects.create(
            order=cls.order,
            label=f"{MARK} split",
            method="equal",
            amount=Decimal("10000"),
        )
        cls.promotion = Promotion.objects.create(
            tenant=a, name=f"{MARK} promo", kind="percent", value=Decimal("10")
        )
        cls.inventory_item = InventoryItem.objects.create(
            tenant=a, name=f"{MARK} harina", unit="kg"
        )
        set_levels(cls.inventory_item, branch_for(a), stock=Decimal("5"))
        cls.recipe = ProductRecipe.objects.create(
            product=cls.product, item=cls.inventory_item, quantity=Decimal("0.2")
        )
        cls.supplier = Supplier.objects.create(tenant=a, name=f"{MARK} proveedor")
        cls.waste_reason = WasteReason.objects.create(tenant=a, name=f"{MARK} merma")
        cls.menu_rule = CategoryAvailabilityRule.objects.create(
            category=cls.category, name=f"{MARK} regla", monday=True
        )
        cls.purchase = PurchaseOrder.objects.create(
            tenant=a, supplier=cls.supplier, notes=MARK
        )
        cls.employee = Employee.objects.create(
            tenant=a, name=f"{MARK} empleado", position="waiter"
        )
        cls.time_entry = TimeEntry.objects.create(
            employee=cls.employee, clock_in=timezone.now() - timedelta(hours=3)
        )
        cls.reservation = Reservation.objects.create(
            tenant=a,
            customer_name=f"{MARK} reserva",
            customer_phone="3000000002",
            party_size=2,
            reserved_for=timezone.now() + timedelta(days=1),
        )

        b_role = Role.objects.create(tenant=cls.other, name="admin")
        cls.intruder = User.objects.create_user(
            email="intruder@b.test",
            password="x",
            tenant=cls.other,
            role=b_role,
            is_staff=True,
        )

    def setUp(self) -> None:
        self.web = Client(raise_request_exception=False)
        self.web.force_login(self.intruder)
        token = AuthToken.create_token(self.intruder)
        self.api = Client(
            raise_request_exception=False,
            HTTP_AUTHORIZATION=f"Bearer {token.plaintext}",
        )

    # --- helpers -------------------------------------------------------

    def _objects(self) -> list[Any]:
        names = {*OBJECT_KWARGS.values(), "inventory_item"}
        return [getattr(self, n) for n in sorted(names)]

    def _fill(self, route: str) -> str:
        def repl(m: re.Match[str]) -> str:
            name = m.group(1)
            if name in LITERAL_KWARGS:
                return LITERAL_KWARGS[name]
            if name == "item_id" and route.startswith(INVENTORY_ITEM_ROUTES):
                return str(self.inventory_item.pk)
            return str(getattr(self, OBJECT_KWARGS[name]).pk)

        return "/" + KWARG_RE.sub(repl, route)

    def _client(self, route: str) -> Client:
        return self.api if route.startswith("api/") else self.web

    # --- tests ---------------------------------------------------------

    def test_every_path_kwarg_is_mapped(self) -> None:
        unknown = {
            name
            for route in tenant_routes()
            for name in KWARG_RE.findall(route)
            if name not in OBJECT_KWARGS and name not in LITERAL_KWARGS
        }
        assert not unknown, f"Add these kwargs to OBJECT_KWARGS: {unknown}"

    def test_reads_never_expose_other_tenant(self) -> None:
        leaks = []
        for route in tenant_routes():
            if route.startswith(JUKEBOX_ROUTES):
                continue
            url = self._fill(route)
            resp = self._client(route).get(url)
            body = resp.content.decode(errors="ignore")
            if MARK in body:
                leaks.append(f"GET {url} -> {resp.status_code} shows tenant A data")
            elif resp.status_code == 200 and (
                route.startswith(PLATFORM_PREFIXES)
                or any(k in OBJECT_KWARGS for k in KWARG_RE.findall(route))
            ):
                leaks.append(f"GET {url} -> 200 on tenant A object")
        assert not leaks, "\n".join(leaks)

    def test_writes_never_change_other_tenant(self) -> None:
        """Every method on another tenant's object must be refused up front.

        404/403/405 mean the view never touched the object. Anything else
        (2xx, 302, 400, 500) means it loaded the foreign id and only a missing
        or bad payload stopped it. Ninja's 422 is raised before the handler.
        """
        before = _snapshot(self._objects())
        bad = []
        for route in tenant_routes():
            if not KWARG_RE.search(route) or route.startswith(JUKEBOX_ROUTES):
                continue
            url = self._fill(route)
            client = self._client(route)
            allowed = REFUSED | ({422} if route.startswith("api/") else set())
            for method in ("post", "put", "patch", "delete"):
                resp = getattr(client, method)(
                    url, data="{}", content_type="application/json"
                )
                if resp.status_code not in allowed:
                    bad.append(f"{method.upper()} {url} -> {resp.status_code}")
        after = _snapshot(self._objects())
        changed = [k for k in before if before[k] != after[k]]
        assert not bad and not changed, (
            f"Tenant A rows changed: {changed}\n" + "\n".join(bad)
        )

    def test_anonymous_public_reads_without_tenant_see_nothing(self) -> None:
        anon = Client()
        for path in ("/api/menu/categories", "/api/menu/products"):
            assert anon.get(path).json()["count"] == 0
        assert anon.get("/api/tables").json()["count"] == 0
        assert anon.get(f"/api/menu/products/{self.product.pk}").status_code == 404
        assert anon.get(f"/api/tables/{self.table.pk}").status_code == 404

    def test_models_with_tenant_are_all_seeded(self) -> None:
        """New tenant-scoped models must get a fixture object here."""
        seeded = {type(o)._meta.label for o in self._objects()}
        exempt = {
            "accounts.AuditLog",
            "accounts.TenantModule",
            "menu.ProductTag",
            "menu.OptionGroup",
            "jukebox.JukeboxQueueItem",
            "orders.DailyClose",
        }
        missing = (
            {
                m._meta.label
                for m in apps.get_models()
                if any(f.name == "tenant" for f in m._meta.fields)
            }
            - seeded
            - exempt
        )
        assert not missing, f"Seed an object for: {missing}"


class TenantlessRowTests(TestCase):
    """Rows without a tenant: hidden from tenant staff, refused in production."""

    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.staff = User.objects.create_user(
            email="staff@casa.test",
            password="x",
            tenant=self.tenant,
            role=Role.objects.create(tenant=self.tenant, name="admin"),
            is_staff=True,
        )

    def test_tenant_staff_gets_404_on_tenantless_order(self) -> None:
        legacy = OrderService.create(table_id=None)
        assert legacy.tenant_id is None
        client = Client(raise_request_exception=False)
        client.force_login(self.staff)
        url = f"/pos/orders/{legacy.pk}/"
        assert client.get(url).status_code == 404
        token = AuthToken.create_token(self.staff)
        api = Client(HTTP_AUTHORIZATION=f"Bearer {token.plaintext}")
        assert api.get(f"/api/orders/{legacy.pk}").status_code == 404

    def test_deploy_check_reports_tenantless_rows(self) -> None:
        from gourmet.apps.accounts.checks import tenantless_rows

        User.objects.create_superuser(email="root@test.com", password="x")
        assert tenantless_rows(None, databases=["default"]) == []
        assert tenantless_rows(None) == []  # without --database it is skipped
        Category.objects.create(name="Legacy")
        errors = tenantless_rows(None, databases=["default"])
        assert [e.id for e in errors] == ["gourmet.E002"]
        assert "menu.Category" in errors[0].msg

    def test_saving_without_tenant_is_refused_when_required(self) -> None:
        from django.core.exceptions import ValidationError
        from django.test import override_settings

        with override_settings(TENANT_REQUIRED=True):
            with self.assertRaises(ValidationError):
                Category.objects.create(name="Huérfana")
            Category.objects.create(tenant=self.tenant, name="Con dueño")
            User.objects.create_superuser(email="root@test.com", password="x")
        Category.objects.create(name="Dev sin tenant")  # allowed outside production
