"""Wyliczenia czujnikow z faktur Energa (bez zaleznosci od Home Assistant).

Portal zwraca wiecej pol, niz zna biblioteka. Termin platnosci, okres
rozliczeniowy i zuzycie kWh czytamy z surowego JSON-a po prawdopodobnych
nazwach pol. Dopoki nie zobaczymy prawdziwej odpowiedzi portalu, te nazwy sa
zalozeniem - atrybut "pola_z_portalu" pokazuje, jakie klucze naprawde przyszly.
"""
from __future__ import annotations

from datetime import date, datetime
import re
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

TYPE_INVOICE = "faktura"
TYPE_NOTE = "nota_odsetkowa"
TYPE_OTHER = "inne"
PAYABLE_TYPES = (TYPE_INVOICE, TYPE_NOTE)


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


def doc_type(inv: Any) -> str:
    """Faktura, nota odsetkowa albo inne: najpierw numer (/FES/, /NOT/), potem typ i tytul z portalu."""
    number = str(getattr(inv, "invoice_number", "") or "").upper()
    if "/NOT/" in number:
        return TYPE_NOTE
    if "/FES/" in number:
        return TYPE_INVOICE
    for text in (_raw(inv).get("documentType"), getattr(inv, "title", None)):
        text = str(text or "").upper()
        if "ODSET" in text or "INTEREST" in text:
            return TYPE_NOTE
        if any(k in text for k in ("FAKT", "INVOICE", "KORYG", "CORRECT", "CREDIT")):
            return TYPE_INVOICE
    # Nieznany dokument liczymy jak fakture (tak bylo przed rozdzieleniem typow).
    return TYPE_INVOICE


def of_type(docs: list, *types: str) -> list:
    return [i for i in docs if doc_type(i) in types]


def doc_key(inv: Any) -> str:
    return inv.document_id or inv.invoice_number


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
    """Najstarszy niezaplacony dokument do zaplaty: faktura albo nota (po terminie, bez terminu po dacie wystawienia)."""
    candidates = [i for i in unpaid(of_type(invoices, *PAYABLE_TYPES)) if amount(i) > 0]
    if not candidates:
        return None
    return min(candidates, key=lambda i: due_date(i)[0] or i.issue_date or date.max)


def year_cost(invoices: list, year: int) -> float:
    return round(sum(amount(i) for i in invoices if i.issue_date and i.issue_date.year == year), 2)


def statistic_id(domain: str, prefix: str, account_number: str) -> str:
    """Identyfikator statystyki zewnetrznej HA: tylko male litery, cyfry i pojedyncze _."""
    slug = "_".join(re.findall(r"[a-z0-9]+", f"{prefix}_{account_number}".lower()))
    return f"{domain}:{slug}"


def monthly_totals(docs: list, typ: str) -> dict[date, float]:
    """Kwota dokumentow danego typu w miesiacu wystawienia."""
    totals: dict[date, float] = {}
    for inv in of_type(docs, typ):
        if inv.issue_date:
            month = inv.issue_date.replace(day=1)
            totals[month] = round(totals.get(month, 0.0) + amount(inv), 2)
    return totals


def monthly_rows(docs: list, typ: str) -> list[tuple[date, float, float]]:
    """(1. dzien miesiaca, kwota w miesiacu wystawienia, suma narastajaca), miesiace bez dokumentow = 0."""
    return rows_from_totals(monthly_totals(docs, typ))


def rows_from_totals(totals: dict[date, float]) -> list[tuple[date, float, float]]:
    """Ciagla seria od najstarszego miesiaca z suma narastajaca."""
    if not totals:
        return []
    rows, total, month, last = [], 0.0, min(totals), max(totals)
    while month <= last:
        state = round(totals.get(month, 0.0), 2)
        total = round(total + state, 2)
        rows.append((month, state, total))
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    return rows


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
        "typ": doc_type(inv),
    }


def invoice_details(inv: Any) -> dict[str, Any]:
    start, end = period(inv)
    due, due_source = due_date(inv)
    return {
        "numer": inv.invoice_number,
        "typ": doc_type(inv),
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


def allocate_monthly(billings: list[dict]) -> list[dict]:
    """Rozliczenia z faktur (od, do, kwh, kwota) rozdzielone na miesiace proporcjonalnie do dni.

    Zwraca ciagla liste {"miesiac": "RRRR-MM", "kwh", "koszt"} od najstarszego miesiaca.
    """
    kwh: dict[date, float] = {}
    cost: dict[date, float] = {}
    for b in billings:
        try:
            start, end = date.fromisoformat(str(b["od"])), date.fromisoformat(str(b["do"]))
        except (KeyError, ValueError):
            continue
        days = (end - start).days + 1
        if days <= 0:
            continue
        per_kwh = float(b.get("kwh") or 0) / days
        per_cost = float(b.get("kwota") or 0) / days
        day = start
        while day <= end:
            month = day.replace(day=1)
            kwh[month] = kwh.get(month, 0.0) + per_kwh
            cost[month] = cost.get(month, 0.0) + per_cost
            day = date.fromordinal(day.toordinal() + 1)
    if not kwh:
        return []
    out, month, last = [], min(kwh), max(kwh)
    while month <= last:
        out.append({"miesiac": month.strftime("%Y-%m"), "kwh": round(kwh.get(month, 0.0), 1), "koszt": round(cost.get(month, 0.0), 2)})
        month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    return out
