from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.audit import log_audit
from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.tenancy import current_tenant

from . import services
from .models import Employee, Shift, TimeEntry

PIN_MAX_FAILS = 10
WEEKDAYS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


def _employees(request):
    tenant = current_tenant(request)
    qs = Employee.objects.all()
    return qs.filter(tenant=tenant) if tenant is not None else qs


def _money(raw: str | None) -> Decimal:
    try:
        value = Decimal((raw or "0").replace(",", ".") or "0")
    except InvalidOperation:
        return Decimal("0")
    return value if value.is_finite() and value >= 0 else Decimal("0")


def _date(raw: str | None, default: date) -> date:
    try:
        return date.fromisoformat(raw or "")
    except ValueError:
        return default


def _apply_form(request, emp: Employee) -> str | None:
    emp.name = request.POST.get("name", "").strip()[:150]
    emp.document = request.POST.get("document", "").strip()[:30]
    position = request.POST.get("position", Employee.Position.OTHER)
    emp.position = position if position in Employee.Position.values else "other"
    emp.monthly_salary = _money(request.POST.get("monthly_salary"))
    emp.hourly_rate = _money(request.POST.get("hourly_rate"))
    pin = request.POST.get("pin", "").strip()
    if pin:
        if not pin.isdigit() or not 4 <= len(pin) <= 8:
            return "El PIN debe tener entre 4 y 8 dígitos."
        emp.set_pin(pin)
        # PINs are unique across the company's branches (DB constraint).
        taken = Employee._base_manager.filter(
            tenant=emp.tenant, pin_hash=emp.pin_hash
        ).exclude(pk=emp.pk)
        if taken.exists():
            return "Ese PIN ya lo tiene otro empleado."
    user_id = request.POST.get("user") or None
    users = get_user_model().objects.filter(is_active=True)
    if emp.tenant_id:
        users = users.filter(tenant_id=emp.tenant_id)
    emp.user = users.filter(pk=user_id).first() if user_id else None
    if not emp.name:
        return "El empleado necesita un nombre."
    return None


def _save(request, emp: Employee) -> bool:
    error = _apply_form(request, emp)
    if error:
        messages.error(request, error)
        return False
    try:
        emp.save()
    except IntegrityError:
        messages.error(request, "Ese PIN o usuario ya lo tiene otro empleado.")
        return False
    return True


def _users(request):
    tenant = current_tenant(request)
    qs = get_user_model().objects.filter(is_active=True, is_staff=True)
    return qs.filter(tenant=tenant) if tenant is not None else qs


@role_required("admin")
def employee_list(request):
    if request.method == "POST":
        emp = Employee(tenant=current_tenant(request))
        if _save(request, emp):
            log_audit(request, "employee.created", emp.name)
            messages.success(request, f"Empleado «{emp.name}» creado")
        return redirect("employee_list")
    employees = _employees(request).select_related("user")
    working = set(
        TimeEntry.objects.filter(
            employee__in=employees, clock_out__isnull=True
        ).values_list("employee_id", flat=True)
    )
    return render(
        request,
        "pos/staff/employees.html",
        {
            "employees": employees,
            "e": Employee(),
            "working": working,
            "positions": Employee.Position.choices,
            "users": _users(request),
        },
    )


@role_required("admin")
def employee_detail(request, employee_id):
    emp = get_object_or_404(_employees(request), pk=employee_id)
    if request.method == "POST":
        emp.is_active = request.POST.get("is_active") == "on"
        if _save(request, emp):
            messages.success(request, "Empleado actualizado")
        return redirect("employee_detail", employee_id=emp.pk)
    return render(
        request,
        "pos/staff/employee_detail.html",
        {
            "employee": emp,
            "entries": emp.time_entries.all()[:40],
            "positions": Employee.Position.choices,
            "users": _users(request),
        },
    )


@role_required("admin")
@require_POST
def time_entry_edit(request, entry_id):
    entry = get_object_or_404(
        TimeEntry.objects.filter(employee__in=_employees(request)), pk=entry_id
    )
    tz = timezone.get_current_timezone()
    try:
        clock_in = datetime.fromisoformat(request.POST["clock_in"]).replace(tzinfo=tz)
        raw_out = request.POST.get("clock_out", "")
        clock_out = (
            datetime.fromisoformat(raw_out).replace(tzinfo=tz) if raw_out else None
        )
    except (KeyError, ValueError):
        messages.error(request, "Fecha u hora inválida")
        return redirect("employee_detail", employee_id=entry.employee_id)
    if clock_out is not None and clock_out <= clock_in:
        messages.error(request, "La salida debe ser después de la entrada")
        return redirect("employee_detail", employee_id=entry.employee_id)
    entry.clock_in, entry.clock_out, entry.edited = clock_in, clock_out, True
    entry.save()
    log_audit(request, "time_entry.edited", entry.employee.name, str(entry.pk)[:8])
    messages.success(request, "Registro corregido")
    return redirect("employee_detail", employee_id=entry.employee_id)


@role_required()
def clock(request):
    """Shared kiosk: employees clock in and out with their PIN."""
    employees = _employees(request)
    if request.method == "POST":
        key = f"payroll:pinfail:{request.user.pk}"
        if cache.get(key, 0) >= PIN_MAX_FAILS:
            messages.error(request, "Demasiados intentos. Espera unos minutos.")
            return redirect("clock")
        emp = services.find_by_pin(employees, request.POST.get("pin", "").strip())
        if emp is None:
            cache.set(key, cache.get(key, 0) + 1, 600)
            messages.error(request, "PIN incorrecto")
            return redirect("clock")
        cache.delete(key)
        entry = services.toggle_clock(emp)
        local = timezone.localtime(entry.clock_out or entry.clock_in)
        if entry.clock_out:
            messages.success(
                request,
                f"Salida de {emp.name} a las {local:%H:%M} ({entry.hours} h)",
            )
        else:
            messages.success(request, f"Entrada de {emp.name} a las {local:%H:%M}")
        return redirect("clock")
    working = (
        TimeEntry.objects.filter(employee__in=employees, clock_out__isnull=True)
        .select_related("employee")
        .order_by("clock_in")
    )
    return render(request, "pos/staff/clock.html", {"working": working})


@role_required("admin")
def schedule(request):
    today = timezone.localdate()
    monday = _date(request.GET.get("week") or request.POST.get("week"), today)
    monday -= timedelta(days=monday.weekday())
    employees = list(_employees(request).filter(is_active=True))
    if request.method == "POST":
        cells = {
            (str(emp.pk), wd): request.POST.get(f"s_{emp.pk}_{wd}", "")
            for emp in employees
            for wd in range(7)
        }
        try:
            services.save_week(employees, monday, cells)
        except ValueError as exc:
            messages.error(request, f"{exc}. Usa el formato 8-16 o 08:00-16:30.")
        else:
            messages.success(request, "Horario guardado")
        return redirect(f"{request.path}?week={monday.isoformat()}")
    shifts = {
        (str(s.employee_id), (s.date - monday).days): s
        for s in Shift.objects.filter(
            employee__in=employees,
            date__gte=monday,
            date__lte=monday + timedelta(days=6),
        )
    }
    rows = []
    for emp in employees:
        cells = []
        for wd in range(7):
            shift = shifts.get((str(emp.pk), wd))
            value = f"{shift.start:%H:%M}-{shift.end:%H:%M}" if shift else ""
            cells.append((wd, value))
        rows.append((emp, cells))
    days = [(WEEKDAYS[i], monday + timedelta(days=i)) for i in range(7)]
    return render(
        request,
        "pos/staff/schedule.html",
        {
            "rows": rows,
            "days": days,
            "monday": monday,
            "prev": monday - timedelta(days=7),
            "next": monday + timedelta(days=7),
        },
    )


def _period(request) -> tuple[date, date]:
    today = timezone.localdate()
    start = _date(request.GET.get("start"), today.replace(day=1))
    end = _date(request.GET.get("end"), today)
    if end < start:
        start, end = end, start
    return start, end


@role_required("admin")
def payroll(request):
    start, end = _period(request)
    employees = _employees(request).filter(is_active=True)
    rows = services.settle(employees, start, end)
    if request.GET.get("format") == "xlsx":
        return _xlsx(rows, start, end)
    return render(
        request,
        "pos/staff/payroll.html",
        {
            "rows": rows,
            "start": start,
            "end": end,
            "grand_total": sum((r.total for r in rows), Decimal("0")),
            "settings_weekly": settings.PAYROLL_WEEKLY_HOURS,
            "unassigned_tips": services.unassigned_tips(
                current_tenant(request), start, end
            ),
        },
    )


def _xlsx(rows, start: date, end: date) -> HttpResponse:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Nómina"
    header = [
        "Empleado",
        "Documento",
        "Cargo",
        "Horas",
        "Horas extra",
        "Básico",
        "Extras",
        "Propinas",
        "Total",
    ]
    ws.append(header)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append(
            [
                r.employee.name,
                r.employee.document,
                r.employee.get_position_display(),
                float(r.hours),
                float(r.overtime_hours),
                float(r.base),
                float(r.overtime_pay),
                float(r.tips),
                float(r.total),
            ]
        )
    for col in "FGHI":
        for cell in ws[col][1:]:
            cell.number_format = '"$"#,##0'
    ws.column_dimensions["A"].width = 26
    ws.freeze_panes = "A2"
    response = HttpResponse(
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    )
    response["Content-Disposition"] = (
        f"attachment; filename=nomina_{start:%Y%m%d}_{end:%Y%m%d}.xlsx"
    )
    wb.save(response)
    return response
