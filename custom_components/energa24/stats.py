"""Miesieczne kwoty faktur i not w statystykach dlugoterminowych HA (karta "statistics graph")."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import calc
from .const import DOMAIN, STAT_UNIT

try:
    from homeassistant.components.recorder.models import StatisticMeanType
except ImportError:  # HA sprzed 2025.4
    StatisticMeanType = None

SERIES = (
    ("faktury", calc.TYPE_INVOICE, "Energa faktury"),
    ("noty", calc.TYPE_NOTE, "Energa noty odsetkowe"),
)


def metadata(statistic_id: str, name: str) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "has_sum": True,
        "name": name,
        "source": DOMAIN,
        "statistic_id": statistic_id,
        "unit_of_measurement": STAT_UNIT,
        "unit_class": None,
    }
    if StatisticMeanType is None:
        meta["has_mean"] = False
    else:
        meta["mean_type"] = StatisticMeanType.NONE
    return meta


def rows_to_statistics(rows: list) -> list[dict[str, Any]]:
    tz = dt_util.get_default_time_zone()
    return [
        {"start": datetime(month.year, month.month, 1, tzinfo=tz), "state": state, "sum": total}
        for month, state, total in rows
    ]


def merge_archive(archive: dict[str, dict[str, float]], docs: list) -> dict[str, dict[str, float]]:
    """Archiwum miesiecy: miesiace z biezacego pobrania nadpisuja stare, starsze zostaja.

    Portal trzyma ok. 24 miesiecy; bez archiwum przesuniecie okna zmienialoby poczatek
    serii i psulo sumy narastajace w statystykach.
    """
    merged = {typ: dict(archive.get(typ, {})) for _p, typ, _n in SERIES}
    for _prefix, typ, _name in SERIES:
        for month, value in calc.monthly_totals(docs, typ).items():
            merged[typ][month.isoformat()] = value
    return merged


def import_statistics(hass: HomeAssistant, account_number: str, archive: dict[str, dict[str, float]]) -> None:
    """Seria liczona z archiwum, wiec jej poczatek nigdy sie nie cofa."""
    for prefix, typ, name in SERIES:
        totals = {date.fromisoformat(k): v for k, v in archive.get(typ, {}).items()}
        rows = calc.rows_from_totals(totals)
        if rows:
            statistic_id = calc.statistic_id(DOMAIN, prefix, account_number)
            async_add_external_statistics(
                hass, metadata(statistic_id, f"{name} {account_number}"), rows_to_statistics(rows)
            )


def import_billing_statistics(hass: HomeAssistant, account_number: str, months: list[dict]) -> None:
    """kWh i koszt z faktur rozdzielone na miesiace zuzycia: energa24:zuzycie_<konto>, energa24:koszt_<konto>."""
    if not months:
        return
    tz = dt_util.get_default_time_zone()
    for prefix, field, unit, name in (("zuzycie", "kwh", "kWh", "Energa zuzycie z faktur"), ("koszt", "koszt", STAT_UNIT, "Energa koszt z faktur")):
        total, rows = 0.0, []
        for m in months:
            year, month = (int(x) for x in m["miesiac"].split("-"))
            state = float(m[field])
            total = round(total + state, 2)
            rows.append({"start": datetime(year, month, 1, tzinfo=tz), "state": state, "sum": total})
        meta = metadata(calc.statistic_id(DOMAIN, prefix, account_number), f"{name} {account_number}")
        meta["unit_of_measurement"] = unit
        if unit == "kWh":
            meta["unit_class"] = "energy"
        async_add_external_statistics(hass, meta, rows)
