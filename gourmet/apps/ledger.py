"""Running-balance statements shared by receivables and payables."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from django.utils import timezone

ZERO = Decimal("0.00")

METHOD_LABELS = {
    "cash": "Efectivo",
    "card": "Tarjeta",
    "transfer": "Transferencia",
    "other": "Otro",
}


@dataclass
class Line:
    when: datetime
    concept: str
    charge: Decimal = ZERO
    payment: Decimal = ZERO
    balance: Decimal = ZERO
    url: str = ""


def statement(lines: list[Line]) -> list[Line]:
    """Sort oldest first and fill the running balance."""
    lines.sort(key=lambda line: line.when)
    balance = ZERO
    for line in lines:
        balance += line.charge - line.payment
        line.balance = balance
    return lines


def oldest_unpaid(lines: list[Line]) -> datetime | None:
    """Date of the oldest charge not covered by payments (FIFO)."""
    paid = sum((line.payment for line in lines), ZERO)
    for line in sorted((x for x in lines if x.charge), key=lambda x: x.when):
        if paid >= line.charge:
            paid -= line.charge
            continue
        return line.when
    return None


def days_since(when: datetime | date | None) -> int | None:
    if when is None:
        return None
    day = timezone.localtime(when).date() if isinstance(when, datetime) else when
    return (timezone.localdate() - day).days
