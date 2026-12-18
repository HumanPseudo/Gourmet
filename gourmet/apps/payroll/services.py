"""Clock-in, schedules and a basic payroll settlement.

The settlement is an operational estimate (base salary, overtime, tips); it does
not replace the legal payroll (prestaciones, seguridad social) done by the
accountant.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import Employee, Shift, TimeEntry, hash_pin

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def find_by_pin(employees, pin: str) -> Employee | None:
    if not pin.isdigit() or not 4 <= len(pin) <= 8:
        return None
    return employees.filter(is_active=True, pin_hash=hash_pin(pin)).first()


@transaction.atomic
def toggle_clock(employee: Employee) -> TimeEntry:
    """Clock out if there is an open entry, otherwise clock in."""
    Employee.objects.select_for_update().get(pk=employee.pk)
    entry = employee.time_entries.filter(clock_out__isnull=True).first()
    now = timezone.now()
    if entry is not None:
        entry.clock_out = now
        entry.save(update_fields=["clock_out"])
        return entry
    return TimeEntry.objects.create(employee=employee, clock_in=now)


def parse_shift(raw: str) -> tuple[time, time] | None:
    """'8-16', '08:00-16:30' -> (start, end). Empty -> None. Bad -> ValueError."""
    raw = raw.replace(" ", "")
    if not raw:
        return None
    try:
        a, b = raw.split("-")
        parts = []
        for chunk in (a, b):
            h, _, m = chunk.partition(":")
            parts.append(time(int(h) % 24, int(m or 0)))
    except ValueError as exc:
        raise ValueError(f"Horario inválido: {raw}") from exc
    return parts[0], parts[1]


def save_week(employees, monday: date, cells: dict[tuple[str, int], str]) -> None:
    """Replace the shifts of the week from ``{(employee_id, weekday): 'h-h'}``."""
    with transaction.atomic():
        for emp in employees:
            for wd in range(7):
                day = monday + timedelta(days=wd)
                parsed = parse_shift(cells.get((str(emp.pk), wd), ""))
                if parsed is None:
                    Shift.objects.filter(employee=emp, date=day).delete()
                else:
                    Shift.objects.update_or_create(
                        employee=emp,
                        date=day,
                        defaults={"start": parsed[0], "end": parsed[1]},
                    )


def _aware(day: date, end: bool = False) -> datetime:
    moment = datetime.combine(day + timedelta(days=1) if end else day, time.min)
    return timezone.make_aware(moment)


@dataclass
class Settlement:
    employee: Employee
    hours: Decimal = ZERO
    regular_hours: Decimal = ZERO
    overtime_hours: Decimal = ZERO
    base: Decimal = ZERO
    overtime_pay: Decimal = ZERO
    tips: Decimal = ZERO
    open_entries: int = 0
    weeks: dict = field(default_factory=dict)

    @property
    def total(self) -> Decimal:
        return (self.base + self.overtime_pay + self.tips).quantize(CENT)


def hourly_value(employee: Employee) -> Decimal:
    if employee.hourly_rate > 0:
        return employee.hourly_rate
    monthly_hours = Decimal(settings.PAYROLL_WEEKLY_HOURS * 5)
    return (employee.monthly_salary / monthly_hours).quantize(CENT)


def settle(employees, start: date, end: date) -> list[Settlement]:
    """Hours, overtime (beyond the weekly limit, per ISO week) and tips."""
    from gourmet.apps.orders.models import Payment

    weekly_limit = Decimal(settings.PAYROLL_WEEKLY_HOURS)
    multiplier = Decimal(str(settings.PAYROLL_OVERTIME_MULTIPLIER))
    days = (end - start).days + 1
    entries = TimeEntry.objects.filter(
        employee__in=employees,
        clock_in__gte=_aware(start),
        clock_in__lt=_aware(end, end=True),
    )
    weekly: dict = defaultdict(lambda: defaultdict(lambda: ZERO))
    open_count: dict = defaultdict(int)
    for entry in entries:
        if entry.clock_out is None:
            open_count[entry.employee_id] += 1
            continue
        week = timezone.localtime(entry.clock_in).isocalendar()[:2]
        weekly[entry.employee_id][week] += entry.hours
    tips = dict(
        Payment.objects.filter(
            order__opened_by__employee__in=employees,
            created_at__gte=_aware(start),
            created_at__lt=_aware(end, end=True),
        )
        .values_list("order__opened_by__employee")
        .annotate(s=Sum("tip"))
    )
    rows = []
    for emp in employees:
        row = Settlement(employee=emp, open_entries=open_count[emp.pk])
        for week, hours in weekly[emp.pk].items():
            extra = max(hours - weekly_limit, ZERO)
            row.weeks[week] = hours
            row.hours += hours
            row.overtime_hours += extra
        row.regular_hours = row.hours - row.overtime_hours
        rate = hourly_value(emp)
        if emp.hourly_rate > 0:
            row.base = (row.regular_hours * rate).quantize(CENT)
            row.overtime_pay = (row.overtime_hours * rate * multiplier).quantize(CENT)
        else:
            row.base = (emp.monthly_salary * days / 30).quantize(CENT)
            row.overtime_pay = (row.overtime_hours * rate * multiplier).quantize(CENT)
        row.tips = (tips.get(emp.pk) or ZERO).quantize(CENT)
        rows.append(row)
    return rows


def unassigned_tips(tenant, start: date, end: date) -> Decimal:
    from gourmet.apps.orders.models import Payment

    qs = Payment.objects.filter(
        created_at__gte=_aware(start), created_at__lt=_aware(end, end=True)
    ).filter(Q(order__opened_by__isnull=True) | Q(order__opened_by__employee=None))
    if tenant is not None:
        qs = qs.filter(order__tenant=tenant)
    return (qs.aggregate(s=Sum("tip"))["s"] or ZERO).quantize(CENT)
