from __future__ import annotations

from datetime import date, datetime, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from gourmet.apps.accounts.models import User
from gourmet.apps.tables.models import Table

from .models import Reservation
from .services import ReservationService


class ReservationServiceTests(TestCase):
    def setUp(self) -> None:
        self.table = Table.objects.create(code="R1", capacity=4)

    def test_create_and_get(self) -> None:
        reserved_for = timezone.make_aware(datetime(2026, 8, 15, 19, 30))
        reservation = ReservationService.create(
            customer_name="Ana",
            customer_phone="3001234567",
            party_size=4,
            reserved_for=reserved_for,
            table_id=self.table.pk,
            notes="Cumpleaños",
        )
        fetched = ReservationService.get(reservation.pk)
        self.assertEqual(fetched.customer_name, "Ana")
        self.assertEqual(fetched.status, Reservation.Status.CONFIRMED)
        self.assertEqual(fetched.table, self.table)

    def test_list_for_date_only_returns_that_day(self) -> None:
        ReservationService.create(
            customer_name="Día 1",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 15, 12, 0)),
            table_id=None,
            notes="",
        )
        ReservationService.create(
            customer_name="Día 2",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 16, 12, 0)),
            table_id=None,
            notes="",
        )
        results = ReservationService.list_for_date(date(2026, 8, 15))
        self.assertEqual(results.count(), 1)
        self.assertEqual(results.first().customer_name, "Día 1")  # type: ignore[union-attr]

    def test_counts_by_day_excludes_cancelled(self) -> None:
        r1 = ReservationService.create(
            customer_name="A",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 15, 12, 0)),
            table_id=None,
            notes="",
        )
        ReservationService.create(
            customer_name="B",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 15, 13, 0)),
            table_id=None,
            notes="",
        )
        ReservationService.cancel(r1)
        counts = ReservationService.counts_by_day(date(2026, 8, 1), date(2026, 8, 31))
        self.assertEqual(counts.get(date(2026, 8, 15)), 1)

    def test_update(self) -> None:
        reservation = ReservationService.create(
            customer_name="Ana",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 15, 19, 0)),
            table_id=None,
            notes="",
        )
        updated = ReservationService.update(
            reservation,
            customer_name="Ana María",
            customer_phone="3000000000",
            party_size=5,
            reserved_for=timezone.make_aware(datetime(2026, 8, 16, 20, 0)),
            table_id=self.table.pk,
            notes="Mesa junto a la ventana",
        )
        self.assertEqual(updated.customer_name, "Ana María")
        self.assertEqual(updated.party_size, 5)
        self.assertEqual(updated.table, self.table)

    def test_cancel(self) -> None:
        reservation = ReservationService.create(
            customer_name="Ana",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 15, 19, 0)),
            table_id=None,
            notes="",
        )
        cancelled = ReservationService.cancel(reservation)
        self.assertEqual(cancelled.status, Reservation.Status.CANCELLED)


class ReservationViewTests(TestCase):
    def setUp(self) -> None:
        self.admin = User.objects.create_superuser(
            email="reservations-admin@test.com",
            password="admin1234",
            name="Admin",
        )
        self.client.force_login(self.admin)
        self.table = Table.objects.create(code="R2", capacity=4)

    def test_calendar_view(self) -> None:
        response = self.client.get(
            reverse("reservation_calendar") + "?year=2026&month=8"
        )
        assert response.status_code == 200

    def test_calendar_view_bad_params_fall_back(self) -> None:
        # Malformed year/month must not 500; they fall back to the current month.
        for qs in ("?year=abc", "?month=13", "?year=2026&month=0"):
            response = self.client.get(reverse("reservation_calendar") + qs)
            assert response.status_code == 200, qs

    def test_list_view_default_today(self) -> None:
        response = self.client.get(reverse("reservation_list"))
        assert response.status_code == 200

    def test_create_reservation(self) -> None:
        response = self.client.post(
            reverse("reservation_list"),
            {
                "action": "create",
                "customer_name": "Carlos",
                "customer_phone": "3009999999",
                "party_size": 3,
                "date": "2026-08-20",
                "time": "20:00",
                "table_id": str(self.table.pk),
                "notes": "",
            },
        )
        assert response.status_code == 302
        assert Reservation.objects.filter(customer_name="Carlos").exists()

    def test_create_reservation_invalid_datetime(self) -> None:
        response = self.client.post(
            reverse("reservation_list"),
            {
                "action": "create",
                "customer_name": "Carlos",
                "customer_phone": "",
                "party_size": 2,
                "date": "not-a-date",
                "time": "20:00",
                "table_id": "",
                "notes": "",
            },
        )
        assert response.status_code == 302
        assert not Reservation.objects.filter(customer_name="Carlos").exists()

    def test_edit_reservation(self) -> None:
        reservation = ReservationService.create(
            customer_name="Carlos",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 20, 20, 0)),
            table_id=None,
            notes="",
        )
        response = self.client.post(
            reverse("reservation_list"),
            {
                "action": "edit",
                "reservation_id": str(reservation.pk),
                "customer_name": "Carlos Actualizado",
                "customer_phone": "",
                "party_size": 4,
                "date": "2026-08-20",
                "time": "21:00",
                "table_id": str(self.table.pk),
                "notes": "",
            },
        )
        assert response.status_code == 302
        reservation.refresh_from_db()
        assert reservation.customer_name == "Carlos Actualizado"
        assert reservation.party_size == 4
        assert reservation.table == self.table

    def test_cancel_reservation(self) -> None:
        reservation = ReservationService.create(
            customer_name="Carlos",
            customer_phone="",
            party_size=2,
            reserved_for=timezone.make_aware(datetime(2026, 8, 20, 20, 0)),
            table_id=None,
            notes="",
        )
        response = self.client.post(
            reverse("reservation_cancel", args=[reservation.pk])
        )
        assert response.status_code == 302
        reservation.refresh_from_db()
        assert reservation.status == Reservation.Status.CANCELLED


class PublicReservationTests(TestCase):
    def setUp(self) -> None:
        from django.core.cache import cache

        from gourmet.apps.accounts.models import Tenant

        cache.clear()
        self.tenant = Tenant.objects.create(name="Casa", slug="casa")
        self.url = reverse("public_reservation_tenant", args=["casa"])
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.data = {
            "customer_name": "Ana",
            "customer_phone": "3001234567",
            "party_size": "4",
            "date": tomorrow.isoformat(),
            "time": "20:00",
            "notes": "cumpleaños",
        }

    def test_anonymous_can_book(self) -> None:
        response = self.client.post(self.url, self.data)
        self.assertContains(response, "Ana")
        r = Reservation.objects.get()
        assert r.tenant == self.tenant
        assert r.party_size == 4
        assert r.source == Reservation.Source.ONLINE
        assert r.notes == "cumpleaños"

    def test_rejects_past_date_and_missing_phone(self) -> None:
        past = {**self.data, "date": "2020-01-01", "customer_phone": ""}
        response = self.client.post(self.url, past)
        self.assertContains(response, "teléfono")
        self.assertContains(response, "futuro")
        assert not Reservation.objects.exists()

    def test_rate_limited_per_ip(self) -> None:
        for _ in range(5):
            self.client.post(self.url, self.data)
        response = self.client.post(self.url, self.data)
        self.assertContains(response, "Demasiadas reservas")
        assert Reservation.objects.count() == 5

    def test_unknown_or_disabled_tenant_is_404(self) -> None:
        from gourmet.apps.accounts.models import TenantModule
        from gourmet.apps.accounts.tenancy import ensure_tenant_modules

        bad = reverse("public_reservation_tenant", args=["nope"])
        assert self.client.get(bad).status_code == 404
        ensure_tenant_modules(self.tenant)
        TenantModule.objects.filter(tenant=self.tenant, module="reservations").update(
            enabled=False
        )
        assert self.client.get(self.url).status_code == 404

    def test_rate_limit_uses_forwarded_ip_behind_proxy(self) -> None:
        with self.settings(TRUSTED_PROXY_HOPS=1):
            for _ in range(5):
                self.client.post(
                    self.url, self.data, HTTP_X_FORWARDED_FOR="spoof, 10.0.0.1"
                )
            other = self.client.post(
                self.url, self.data, HTTP_X_FORWARDED_FOR="10.0.0.2"
            )
        self.assertContains(other, "Ana")  # a different client is not blocked
        assert Reservation.objects.filter(client_ip="10.0.0.1").count() == 5
        assert Reservation.objects.filter(client_ip="10.0.0.2").count() == 1

    def test_late_evening_booking_uses_local_time(self) -> None:
        """23:30 in Bogotá is 04:30 UTC next day; it must stay on the chosen date."""
        response = self.client.post(self.url, {**self.data, "time": "23:30"})
        assert response.status_code == 200
        r = Reservation.objects.get()
        local = timezone.localtime(r.reserved_for)
        assert local.date().isoformat() == self.data["date"]
        assert (local.hour, local.minute) == (23, 30)
        assert str(timezone.get_current_timezone()) == "America/Bogota"


class ReservationReminderTests(TestCase):
    def setUp(self) -> None:
        from gourmet.apps.accounts.models import Tenant

        self.tenant = Tenant.objects.create(
            name="Casa", slug="casa", business_name="Casa Ajiaco"
        )
        self.admin = User.objects.create_superuser(
            email="rem@test.com", password="admin1234"
        )
        self.client.force_login(self.admin)
        tomorrow = timezone.localdate() + timedelta(days=1)
        at = timezone.make_aware(datetime.combine(tomorrow, datetime.min.time()))
        self.r = Reservation.objects.create(
            tenant=self.tenant,
            customer_name="Ana",
            customer_phone="300 123 4567",
            party_size=4,
            reserved_for=at.replace(hour=20),
        )

    def _make(self, days: int, **kwargs) -> Reservation:
        day = timezone.localdate() + timedelta(days=days)
        at = timezone.make_aware(datetime.combine(day, datetime.min.time()))
        return Reservation.objects.create(
            tenant=self.tenant,
            customer_name=kwargs.pop("name", "X"),
            customer_phone=kwargs.pop("phone", "3001112233"),
            reserved_for=at.replace(hour=21),
            **kwargs,
        )

    def test_queue_has_only_upcoming_unreminded_with_phone(self) -> None:
        self._make(3, name="Lejos")
        self._make(1, name="SinTel", phone="")
        self._make(1, name="Cancelada", status=Reservation.Status.CANCELLED)
        self._make(-1, name="Ayer")
        names = [
            r.customer_name for r in ReservationService.pending_reminders(self.tenant)
        ]
        assert names == ["Ana"]

    def test_remind_marks_and_redirects_to_whatsapp(self) -> None:
        response = self.client.post(reverse("reservation_remind", args=[self.r.pk]))
        assert response.status_code == 302
        url = response["Location"]
        assert url.startswith("https://wa.me/573001234567?text=")
        assert "Casa%20Ajiaco" in url
        assert "ma%C3%B1ana" in url  # "mañana"
        assert "20%3A00" in url
        self.r.refresh_from_db()
        assert self.r.reminded_at is not None
        assert not ReservationService.pending_reminders(self.tenant).exists()

    def test_remind_requires_post_and_tenant_scope(self) -> None:
        from gourmet.apps.accounts.models import Role, Tenant

        url = reverse("reservation_remind", args=[self.r.pk])
        assert self.client.get(url).status_code == 405
        other = Tenant.objects.create(name="Otra", slug="otra")
        waiter = User.objects.create_user(
            email="w2@test.com",
            password="admin1234",
            tenant=other,
            is_staff=True,
            role=Role.objects.create(tenant=other, name="waiter"),
        )
        self.client.force_login(waiter)
        assert self.client.post(url).status_code == 404

    def test_list_shows_pending_count(self) -> None:
        response = self.client.get(reverse("reservation_list"))
        self.assertContains(response, "Por recordar (1)")
        page = self.client.get(reverse("reservation_reminders"))
        self.assertContains(page, "Ana")

    def test_whatsapp_number_normalisation(self) -> None:
        from .views import whatsapp_number

        assert whatsapp_number("300 123 4567") == "573001234567"
        assert whatsapp_number("+57 300-123-4567") == "573001234567"
        assert whatsapp_number("6012345678") == "6012345678"
