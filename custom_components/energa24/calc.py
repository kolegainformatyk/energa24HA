"""Wyliczenia czujnikow z faktur Energa (bez zaleznosci od Home Assistant).

Portal zwraca wiecej pol, niz zna biblioteka. Termin platnosci, okres
rozliczeniowy i zuzycie kWh czytamy z surowego JSON-a po prawdopodobnych
nazwach pol. Dopoki nie zobaczymy prawdziwej odpowiedzi portalu, te nazwy sa
zalozeniem - atrybut "pola_z_portalu" pokazuje, jakie klucze naprawde przyszly.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

DUE_DATE_KEYS = (
    "dueDate",
    "paymentDueDate",
    "paymentDeadline",
    "paymentTerm",
    "paymentTermDate",
    "termDate",
)
PERIOD_KEYS = (
    ("periodFrom", "periodTo"),
    ("billingPeriodFrom", "billingPeriodTo"),
    ("settlementPeriodFrom", "settlementPeriodTo"),
    ("dateFrom", "dateTo"),
    ("startDate", "endDate"),
)
CONSUMPTION_KEYS = ("consumption", "consumptionKwh", "energyConsumption", "usage", "kwh")


def parse_date(value: Any) -> date | None:
    """Data z 'RRRR-MM-DD' albo z poczatku daty ISO z godzina."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _raw(inv: Any) -> dict:
    raw = getattr(inv, "raw", None)
    return raw if isinstance(raw, dict) else {}


def is_paid(inv: Any) -> bool:
    return str(getattr(inv, "status", "")).upper() == "PAID"


def amount(inv: Any) -> float:
    try:
        return float(inv.amount or 0)
    except (TypeError, ValueError):
        return 0.0


def due_date(inv: Any) -> tuple[date | None, str | None]:
    """(termin, zrodlo). Pole terminu z portalu, a gdy go brak - paymentDate."""
    raw = _raw(inv)
    for key in DUE_DATE_KEYS:
        found = parse_date(raw.get(key))
        if found:
            return found, key
    if inv.payment_date:
        return inv.payment_date, "paymentDate"
    return None, None


def period(inv: Any) -> tuple[date | None, date | None]:
    raw = _raw(inv)
    for start_key, end_key in PERIOD_KEYS:
        start, end = parse_date(raw.get(start_key)), parse_date(raw.get(end_key))
        if start or end:
            return start, end
    return None, None


def consumption_kwh(inv: Any) -> float | None:
    raw = _raw(inv)
    for key in CONSUMPTION_KEYS:
        value = raw.get(key)
        if isinstance(value, bool) or value is None:
            continue
        try:
            return float(str(value).replace(",", "."))
        except ValueError:
            continue
    return None


def sort_newest_first(invoices: list) -> list:
    return sorted(invoices, key=lambda i: i.issue_date or date.min, reverse=True)


def latest_invoice(invoices: list) -> Any | None:
    dated = [i for i in invoices if i.issue_date]
    if dated:
        return max(dated, key=lambda i: i.issue_date)
    return invoices[0] if invoices else None


def unpaid(invoices: list) -> list:
    return [i for i in invoices if not is_paid(i)]


def next_payment(invoices: list) -> Any | None:
    """Najstarsza niezaplacona faktura (po terminie, a bez terminu po dacie wystawienia)."""
    candidates = [i for i in unpaid(invoices) if amount(i) > 0]
    if not candidates:
        return None
    return min(candidates, key=lambda i: due_date(i)[0] or i.issue_date or date.max)


def year_cost(invoices: list, year: int) -> float:
    return round(sum(amount(i) for i in invoices if i.issue_date and i.issue_date.year == year), 2)


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def invoice_summary(inv: Any) -> dict[str, Any]:
    start, end = period(inv)
    due, _ = due_date(inv)
    return {
        "numer": inv.invoice_number,
        "data": _iso(inv.issue_date),
        "termin": _iso(due),
        "okres_od": _iso(start),
        "okres_do": _iso(end),
        "kwota": round(amount(inv), 2),
        "zaplacona": is_paid(inv),
    }


def invoice_details(inv: Any) -> dict[str, Any]:
    start, end = period(inv)
    due, due_source = due_date(inv)
    return {
        "numer": inv.invoice_number,
        "tytul": inv.title,
        "data_wystawienia": _iso(inv.issue_date),
        "termin_platnosci": _iso(due),
        "termin_platnosci_zrodlo": due_source,
        "okres_od": _iso(start),
        "okres_do": _iso(end),
        "zaplacona": "tak" if is_paid(inv) else "nie",
        "zuzycie_kwh": consumption_kwh(inv),
        "odsetki": inv.accrued_interest,
        "pola_z_portalu": sorted(_raw(inv)),
    }
