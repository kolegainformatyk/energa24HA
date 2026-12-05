"""Czujniki Energa 24: saldo, ostatnia faktura, najblizsza platnosc, lista, koszt roku, noty."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import calc
from .const import CURRENCY, DOMAIN, INVOICE_LIST_LIMIT
from .coordinator import Energa24Coordinator

BALANCE_NOTE = (
    "Wartość dokładnie taka, jak zwraca portal (bez zmiany znaku). Znak nie jest "
    "potwierdzony: przykład w bibliotece ma -45,50 przy statusie UNPAID (ujemne = "
    "do zapłaty), a jej opis mówi, że ujemne = nadpłata. Porównaj ze stanem w portalu."
)


def balance_value(acc: dict) -> float | None:
    return acc["balance"].balance if acc.get("balance") else None


def balance_attrs(acc: dict) -> dict[str, Any]:
    bal = acc.get("balance")
    return {
        "status": bal.status if bal else None,
        "limit_osiagniety": bal.max_limit_reached if bal else None,
        "znaczenie_znaku": BALANCE_NOTE,
    }


def _invoices(acc: dict) -> list:
    return calc.of_type(acc["invoices"], calc.TYPE_INVOICE)


def _notes(acc: dict) -> list:
    return calc.of_type(acc["invoices"], calc.TYPE_NOTE)


def last_invoice_value(acc: dict) -> float | None:
    inv = calc.latest_invoice(_invoices(acc))
    return round(calc.amount(inv), 2) if inv else None


def last_invoice_attrs(acc: dict) -> dict[str, Any]:
    inv = calc.latest_invoice(_invoices(acc))
    return calc.invoice_details(inv) if inv else {}


def next_payment_value(acc: dict):
    inv = calc.next_payment(acc["invoices"])
    return calc.due_date(inv)[0] if inv else None


def next_payment_attrs(acc: dict) -> dict[str, Any]:
    open_invoices = calc.unpaid(calc.of_type(acc["invoices"], *calc.PAYABLE_TYPES))
    inv = calc.next_payment(acc["invoices"])
    return {
        "numer": inv.invoice_number if inv else None,
        "typ": calc.doc_type(inv) if inv else None,
        "kwota": round(calc.amount(inv), 2) if inv else None,
        "termin_platnosci_zrodlo": calc.due_date(inv)[1] if inv else None,
        "liczba_niezaplaconych": len(open_invoices),
        "suma_niezaplaconych": round(sum(calc.amount(i) for i in open_invoices), 2),
    }


def invoices_value(acc: dict) -> int:
    return len(acc["invoices"])


def invoices_attrs(acc: dict) -> dict[str, Any]:
    newest = calc.sort_newest_first(acc["invoices"])[:INVOICE_LIST_LIMIT]
    return {"faktury": [calc.invoice_summary(i) for i in newest]}


def year_value(acc: dict) -> float:
    return calc.year_cost(_invoices(acc), dt_util.now().year)


def year_attrs(acc: dict) -> dict[str, Any]:
    year = dt_util.now().year
    return {
        "rok": year,
        "liczba_faktur": sum(
            1 for i in _invoices(acc) if i.issue_date and i.issue_date.year == year
        ),
        "suma_not": calc.year_cost(_notes(acc), year),
    }


def notes_value(acc: dict) -> float:
    return round(sum(calc.amount(i) for i in calc.unpaid(_notes(acc))), 2)


def notes_attrs(acc: dict) -> dict[str, Any]:
    notes = calc.sort_newest_first(_notes(acc))
    return {
        "liczba_niezaplaconych": len(calc.unpaid(notes)),
        "noty": [calc.invoice_summary(i) for i in notes[:INVOICE_LIST_LIMIT]],
    }


@dataclass(frozen=True, kw_only=True)
class EnergaSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict], Any]
    attrs_fn: Callable[[dict], dict[str, Any]]


SENSORS: tuple[EnergaSensorDescription, ...] = (
    EnergaSensorDescription(
        key="saldo",
        name="Energa saldo",
        icon="mdi:cash",
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=balance_value,
        attrs_fn=balance_attrs,
    ),
    EnergaSensorDescription(
        key="ostatnia_faktura",
        name="Energa ostatnia faktura",
        icon="mdi:file-document-outline",
        native_unit_of_measurement=CURRENCY,
        value_fn=last_invoice_value,
        attrs_fn=last_invoice_attrs,
    ),
    EnergaSensorDescription(
        key="najblizsza_platnosc",
        name="Energa najbliższa płatność",
        icon="mdi:calendar-clock",
        device_class=SensorDeviceClass.DATE,
        value_fn=next_payment_value,
        attrs_fn=next_payment_attrs,
    ),
    EnergaSensorDescription(
        key="faktury",
        name="Energa faktury",
        icon="mdi:file-multiple-outline",
        value_fn=invoices_value,
        attrs_fn=invoices_attrs,
    ),
    EnergaSensorDescription(
        key="koszt_rok",
        name="Energa koszt w tym roku",
        icon="mdi:cash-multiple",
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=year_value,
        attrs_fn=year_attrs,
    ),
    EnergaSensorDescription(
        key="rozliczenia",
        name="Energa zużycie z faktur",
        icon="mdi:chart-bar",
        native_unit_of_measurement="kWh",
        value_fn=lambda acc: round(sum(m["kwh"] for m in (acc.get("miesiace") or [])[-12:]), 1) if acc.get("miesiace") else None,
        attrs_fn=lambda acc: {"miesiace": acc.get("miesiace") or [], "opis": "kWh i koszt z faktur rozdzielone na miesiace zuzycia; stan = ostatnie 12 miesiecy"},
    ),
    EnergaSensorDescription(
        key="noty_odsetkowe",
        name="Energa noty odsetkowe",
        icon="mdi:percent-circle-outline",
        native_unit_of_measurement=CURRENCY,
        value_fn=notes_value,
        attrs_fn=notes_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: Energa24Coordinator = entry.runtime_data
    accounts = list(coordinator.data)
    async_add_entities(
        EnergaSensor(coordinator, number, description, len(accounts) > 1)
        for number in accounts
        for description in SENSORS
    )


class EnergaSensor(CoordinatorEntity[Energa24Coordinator], SensorEntity):
    entity_description: EnergaSensorDescription

    def __init__(
        self,
        coordinator: Energa24Coordinator,
        account_number: str,
        description: EnergaSensorDescription,
        several_accounts: bool,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._account_number = account_number
        self._attr_unique_id = f"{DOMAIN}_{account_number}_{description.key}"
        if several_accounts:
            self._attr_name = f"{description.name} {account_number}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, account_number)},
            name=f"Energa konto {account_number}",
            manufacturer="Energa",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _account(self) -> dict | None:
        return (self.coordinator.data or {}).get(self._account_number)

    @property
    def available(self) -> bool:
        return super().available and self._account is not None

    @property
    def native_value(self):
        account = self._account
        return self.entity_description.value_fn(account) if account else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        account = self._account
        attrs = self.entity_description.attrs_fn(account) if account else {}
        return {"numer_konta": self._account_number, **attrs}
