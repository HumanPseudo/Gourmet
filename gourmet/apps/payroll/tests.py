from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gourmet.apps.accounts.models import Role, Tenant, User
from gourmet.apps.orders.models import Order, Payment

from . import services
from .models import Employee, Shift, TimeEntry

D = Decimal


def at(day: date, hour: int) -> datetime:
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour))


@override_settings(PAYROLL_WEEKLY_HOURS=42, PAYROLL_OVERTIME_MULTIPLIER=1.25)
class PayrollTests(TestCase):
    def setUp(self) -> None:
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.role = Role.objects.create(tenant=self.tenant, name="waiter")
        self.waiter_user = User.objects.create_user(
            email="m@test.com",
            password="x",
            tenant=self.tenant,
            is_staff=True,
            role=self.role,
        )
        self.emp = Employee.objects.create(
            tenant=self.tenant,
            name="Mario",
            monthly_salary=D("2100000"),
            user=self.waiter_user,
        )
        self.emp.set_pin("1234")
        self.emp.save()
        self.admin = User.objects.create_superuser(email="adm@test.com", password="x")
        self.monday = date(2026, 12, 7)

    def test_overtime_counts_hours_beyond_the_weekly_limit(self) -> None:
        for i in range(5):  # 5 days x 10 h = 50 h -> 8 h overtime
            day = self.monday + timedelta(days=i)
            TimeEntry.objects.create(
                employee=self.emp, clock_in=at(day, 8), clock_out=at(day, 18)
            )
        end = self.monday + timedelta(days=29)
        (row,) = services.settle(Employee.objects.all(), self.monday, end)
        assert row.hours == D("50") and row.overtime_hours == D("8")
        # 2.100.000 / (42*5) = 10.000/h -> 8 h x 10.000 x 1.25
        assert row.overtime_pay == D("100000.00")
        assert row.base == D("2100000.00")  # 30-day period

    def test_hourly_employee_and_open_entries(self) -> None:
        part = Employee.objects.create(
            tenant=self.tenant, name="Lu", hourly_rate=D("8000")
        )
        TimeEntry.objects.create(
            employee=part,
            clock_in=at(self.monday, 18),
            clock_out=at(self.monday, 22),
        )
        TimeEntry.objects.create(employee=part, clock_in=at(self.monday, 23))
        rows = services.settle(
            Employee.objects.filter(pk=part.pk), self.monday, self.monday
        )
        assert rows[0].base == D("32000.00")
        assert rows[0].open_entries == 1

    def test_tips_follow_the_waiter_who_opened_the_order(self) -> None:
        today = timezone.localdate()
        order = Order.objects.create(tenant=self.tenant, opened_by=self.waiter_user)
        Payment.objects.create(
            order=order, amount=D("50000"), tip=D("5000"), method="cash"
        )
        qr = Order.objects.create(tenant=self.tenant, source=Order.Source.QR)
        Payment.objects.create(
            order=qr, amount=D("10000"), tip=D("1000"), method="card"
        )
        (row,) = services.settle(Employee.objects.all(), today, today)
        assert row.tips == D("5000.00")
        assert services.unassigned_tips(self.tenant, today, today) == D("1000.00")

    def test_clock_kiosk_toggles_with_pin_and_rejects_bad_pin(self) -> None:
        self.client.force_login(self.waiter_user)
        self.client.post(reverse("clock"), {"pin": "1234"})
        assert self.emp.time_entries.get().clock_out is None
        self.client.post(reverse("clock"), {"pin": "1234"})
        assert self.emp.time_entries.get().clock_out is not None
        self.client.post(reverse("clock"), {"pin": "9999"})
        assert self.emp.time_entries.count() == 1

    def test_pin_is_not_stored_in_clear_and_is_unique(self) -> None:
        assert "1234" not in self.emp.pin_hash
        boss = User.objects.create_user(
            email="boss@test.com",
            password="x",
            tenant=self.tenant,
            is_staff=True,
            role=Role.objects.create(tenant=self.tenant, name="admin"),
        )
        self.client.force_login(boss)
        self.client.post(reverse("employee_list"), {"name": "Otro", "pin": "1234"})
        assert Employee.objects.count() == 1

    def test_schedule_save_and_parse(self) -> None:
        self.client.force_login(self.admin)
        self.client.post(
            reverse("schedule"),
            {
                "week": self.monday.isoformat(),
                f"s_{self.emp.pk}_0": "8-16",
                f"s_{self.emp.pk}_1": "14:00-22:30",
            },
        )
        shifts = list(Shift.objects.order_by("date"))
        assert [(s.start.hour, s.end.hour) for s in shifts] == [(8, 16), (14, 22)]
        bad = self.client.post(
            reverse("schedule"),
            {"week": self.monday.isoformat(), f"s_{self.emp.pk}_0": "ocho"},
        )
        assert bad.status_code == 302
        assert Shift.objects.count() == 2

    def test_payroll_page_excel_and_time_fix(self) -> None:
        self.client.force_login(self.admin)
        entry = TimeEntry.objects.create(employee=self.emp, clock_in=at(self.monday, 8))
        self.client.post(
            reverse("time_entry_edit", args=[entry.pk]),
            {"clock_in": "2026-12-07T08:00", "clock_out": "2026-12-07T16:00"},
        )
        entry.refresh_from_db()
        assert entry.hours == D("8.00") and entry.edited
        page = self.client.get(
            reverse("payroll"), {"start": "2026-12-07", "end": "2026-12-13"}
        )
        assert page.status_code == 200
        assert page.context["rows"][0].hours == D("8.00")
        xlsx = self.client.get(
            reverse("payroll"),
            {"start": "2026-12-07", "end": "2026-12-13", "format": "xlsx"},
        )
        assert xlsx["Content-Type"].startswith("application/vnd.openxmlformats")

    def test_waiter_cannot_open_payroll_and_tenants_are_isolated(self) -> None:
        self.client.force_login(self.waiter_user)
        assert self.client.get(reverse("payroll")).status_code == 403
        other = Tenant.objects.create(name="Otra", slug="otra")
        admin2 = User.objects.create_user(
            email="a2@test.com",
            password="x",
            tenant=other,
            is_staff=True,
            role=Role.objects.create(tenant=other, name="admin"),
        )
        self.client.force_login(admin2)
        assert (
            self.client.get(reverse("employee_detail", args=[self.emp.pk])).status_code
            == 404
        )
        # Another restaurant's PIN does not clock this employee.
        self.client.post(reverse("clock"), {"pin": "1234"})
        assert not self.emp.time_entries.exists()
