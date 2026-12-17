from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from gourmet.apps.accounts.auth import role_required
from gourmet.apps.accounts.models import Tenant
from gourmet.apps.accounts.net import client_ip
from gourmet.apps.accounts.tenancy import current_tenant as _tenant
from gourmet.apps.accounts.tenancy import tenant_module_map
from gourmet.apps.tables.models import Table

from .models import Reservation
from .services import ReservationService


def _redirect_to_date(selected_date: date):
    return redirect(f"{reverse('reservation_list')}?date={selected_date.isoformat()}")


def _parse_date(value: str | None, default: date) -> date:
    if not value:
        return default
    try:
        return date.fromisoformat(value)
    except ValueError:
        return default


def _parse_reserved_for(request) -> datetime | None:
    day = request.POST.get("date", "")
    hour = request.POST.get("time", "")
    try:
        parsed_time = datetime.strptime(hour, "%H:%M").time()
        naive = datetime.combine(date.fromisoformat(day), parsed_time)
    except ValueError:
        return None
    return timezone.make_aware(naive)


@role_required("waiter", "admin")
def reservation_calendar(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get("year", today.year))
        month = int(request.GET.get("month", today.month))
        first_day = date(year, month, 1)
    except (ValueError, TypeError):
        year, month = today.year, today.month
        first_day = date(year, month, 1)
    last_day_num = calendar.monthrange(year, month)[1]
    last_day = date(year, month, last_day_num)
    counts = ReservationService.counts_by_day(
        first_day, last_day, tenant=_tenant(request)
    )

    def _cell(day: date) -> tuple[date, int | None]:
        return (day, counts.get(day, 0)) if day.month == month else (day, None)

    cal = calendar.Calendar(firstweekday=0)
    weeks = [
        [_cell(day) for day in week] for week in cal.monthdatescalendar(year, month)
    ]

    prev_month = (first_day.replace(day=1) - timedelta(days=1)).replace(day=1)
    next_month = (last_day + timedelta(days=1)).replace(day=1)

    return render(
        request,
        "pos/reservations/reservation_calendar.html",
        {
            "weeks": weeks,
            "month_name": first_day.strftime("%B %Y"),
            "today": today,
            "prev_year": prev_month.year,
            "prev_month": prev_month.month,
            "next_year": next_month.year,
            "next_month": next_month.month,
        },
    )


@role_required("waiter", "admin")
def reservation_list(request):
    today = timezone.localdate()
    selected_date = _parse_date(request.GET.get("date"), today)

    if request.method == "POST":
        action = request.POST.get("action")
        reserved_for = _parse_reserved_for(request)
        if action == "create":
            if not reserved_for:
                messages.error(request, "Fecha y hora inválidas")
            else:
                r = ReservationService.create(
                    customer_name=request.POST.get("customer_name", "").strip(),
                    customer_phone=request.POST.get("customer_phone", "").strip(),
                    party_size=int(request.POST.get("party_size", 2)),
                    reserved_for=reserved_for,
                    table_id=request.POST.get("table_id") or None,
                    notes=request.POST.get("notes", "").strip(),
                    tenant=_tenant(request),
                )
                messages.success(request, f"Reserva creada para {r.customer_name}")
                selected_date = timezone.localtime(reserved_for).date()
        elif action == "edit":
            tenant = _tenant(request)
            rq = Reservation.objects.filter(pk=request.POST.get("reservation_id"))
            if tenant:
                rq = rq.filter(tenant=tenant)
            reservation = get_object_or_404(rq)
            if not reserved_for:
                messages.error(request, "Fecha y hora inválidas")
            else:
                ReservationService.update(
                    reservation,
                    customer_name=request.POST.get("customer_name", "").strip(),
                    customer_phone=request.POST.get("customer_phone", "").strip(),
                    party_size=int(request.POST.get("party_size", 2)),
                    reserved_for=reserved_for,
                    table_id=request.POST.get("table_id") or None,
                    notes=request.POST.get("notes", "").strip(),
                )
                messages.success(request, "Reserva actualizada")
                selected_date = timezone.localtime(reserved_for).date()
        return _redirect_to_date(selected_date)

    reservations = ReservationService.list_for_date(
        selected_date, tenant=_tenant(request)
    )
    tq = Table.objects.filter(is_active=True)
    tenant = _tenant(request)
    if tenant:
        tq = tq.filter(tenant=tenant)
    tables = tq.order_by("code")
    public_url = request.build_absolute_uri(
        reverse("public_reservation_tenant", args=[tenant.slug])
        if tenant
        else reverse("public_reservation")
    )
    return render(
        request,
        "pos/reservations/reservation_list.html",
        {
            "public_url": public_url,
            "reservations": reservations,
            "tables": tables,
            "selected_date": selected_date,
            "prev_date": selected_date - timedelta(days=1),
            "next_date": selected_date + timedelta(days=1),
        },
    )


@role_required("waiter", "admin")
@require_POST
def reservation_cancel(request, reservation_id):
    reservation = ReservationService.get(reservation_id, tenant=_tenant(request))
    ReservationService.cancel(reservation)
    messages.success(request, "Reserva cancelada")
    selected_date = timezone.localtime(reservation.reserved_for).date()
    return _redirect_to_date(selected_date)


PUBLIC_MAX_PER_HOUR = 5
PUBLIC_MAX_DAYS_AHEAD = 60
PUBLIC_MAX_PARTY = 20


def _public_tenant(slug: str | None) -> Tenant | None:
    if slug is None:
        return None
    tenant = Tenant.objects.filter(slug=slug, is_active=True).first()
    if tenant is None or not tenant_module_map(tenant).get("reservations", True):
        raise Http404
    return tenant


def _public_errors(request, reserved_for: datetime | None) -> list[str]:
    errors = []
    if not request.POST.get("customer_name", "").strip():
        errors.append("Escribe tu nombre.")
    if len(request.POST.get("customer_phone", "").strip()) < 7:
        errors.append("Escribe un teléfono de contacto válido.")
    try:
        party = int(request.POST.get("party_size", "0"))
    except ValueError:
        party = 0
    if not 1 <= party <= PUBLIC_MAX_PARTY:
        errors.append(f"El número de personas debe estar entre 1 y {PUBLIC_MAX_PARTY}.")
    now = timezone.now()
    if reserved_for is None:
        errors.append("Elige una fecha y hora válidas.")
    elif not now < reserved_for <= now + timedelta(days=PUBLIC_MAX_DAYS_AHEAD):
        errors.append(
            "La reserva debe ser en el futuro y dentro de "
            f"{PUBLIC_MAX_DAYS_AHEAD} días."
        )
    return errors


def public_reservation(request, slug: str | None = None):
    """Anonymous booking form shared as a link (social media, WhatsApp, Maps)."""
    tenant = _public_tenant(slug)
    if tenant is not None:
        request.tenant = tenant  # branding on the public page
    errors: list[str] = []
    if request.method == "POST":
        ip = client_ip(request) or None
        # Counted in the database so the limit holds across workers and restarts.
        recent = Reservation.objects.filter(
            source=Reservation.Source.ONLINE,
            client_ip=ip,
            created_at__gte=timezone.now() - timedelta(hours=1),
        ).count()
        reserved_for = _parse_reserved_for(request)
        errors = _public_errors(request, reserved_for)
        if recent >= PUBLIC_MAX_PER_HOUR:
            errors = ["Demasiadas reservas desde esta conexión. Llámanos por favor."]
        if not errors and reserved_for is not None:
            reservation = ReservationService.create(
                customer_name=request.POST["customer_name"].strip()[:150],
                customer_phone=request.POST["customer_phone"].strip()[:30],
                party_size=int(request.POST["party_size"]),
                reserved_for=reserved_for,
                table_id=None,
                notes=request.POST.get("notes", "").strip()[:300],
                tenant=tenant,
                source=Reservation.Source.ONLINE,
                client_ip=ip,
            )
            return render(
                request,
                "pos/reservations/public_done.html",
                {"reservation": reservation},
            )
    return render(
        request,
        "pos/reservations/public_form.html",
        {
            "errors": errors,
            "form": request.POST,
            "min_date": timezone.localdate().isoformat(),
        },
    )
