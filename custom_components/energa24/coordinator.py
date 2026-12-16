"""Koordynator: saldo i najnowsze dokumenty co 6 godzin, pelna historia co 24 godziny."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import logging
import os
import re
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import calc, pdftext, stats
from .const import (
    DOMAIN,
    FULL_HISTORY_INTERVAL,
    HISTORY_START,
    INVOICE_MAX_PAGES,
    INVOICE_PAGE_SIZE,
    RECENT_DAYS,
    UPDATE_INTERVAL,
)
from .vendor_energa import EnergaAuthError, EnergaClient, EnergaError

_LOGGER = logging.getLogger(__name__)


async def fetch_invoices(
    client: EnergaClient, account_number: str, date_from: date, date_to: date
) -> list:
    """Dokumenty z zakresu dat, wszystkie strony, bez duplikatow."""
    seen: dict[str, Any] = {}
    for page in range(INVOICE_MAX_PAGES):
        batch = await client.get_invoices(
            account_number,
            date_from=date_from,
            date_to=date_to,
            page=page,
            size=INVOICE_PAGE_SIZE,
        )
        before = len(seen)
        for inv in batch:
            seen.setdefault(calc.doc_key(inv), inv)
        # Konczymy dopiero, gdy strona nie wnosi nic nowego (portal moze ograniczac rozmiar strony).
        if not batch or len(seen) == before:
            break
    return calc.sort_newest_first(list(seen.values()))


class Energa24Coordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Jedno logowanie na wpis konfiguracji, tokeny tylko w pamieci klienta."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: EnergaClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self._logged_in = False
        # Pamiec dokumentow i czas ostatniej pelnej historii, osobno dla kazdego konta.
        self._docs: dict[str, dict[str, Any]] = {}
        self._last_full: dict[str, datetime] = {}
        self._store = Store(hass, 1, f"{DOMAIN}_archiwum_{getattr(entry, 'entry_id', 'test')}")
        self._archive: dict[str, Any] | None = None
        self._wide_range_ok = True
        # Odczyt PDF faktur (kWh, okres) w tle, po jednym zadaniu na konto.
        self._billing_tasks: dict[str, asyncio.Task] = {}

    async def _fetch_documents(self, number: str, now: datetime) -> list:
        """Pelna historia, gdy minelo 24 h; inaczej ostatnie dni scalone z pamiecia."""
        today = now.date()
        last_full = self._last_full.get(number)
        full = last_full is None or now - last_full >= FULL_HISTORY_INTERVAL
        if full and self._wide_range_ok:
            try:
                fetched = await fetch_invoices(self.client, number, HISTORY_START, today)
            except EnergaAuthError:
                raise
            except EnergaError:
                # Portal odrzucil szeroki zakres: dalej pelne pobrania z 731 dni.
                self._wide_range_ok = False
                fetched = await fetch_invoices(self.client, number, today - timedelta(days=731), today)
        elif full:
            fetched = await fetch_invoices(self.client, number, today - timedelta(days=731), today)
        else:
            fetched = await fetch_invoices(self.client, number, today - timedelta(days=RECENT_DAYS), today)
        if full:
            # Pelna lista zastepuje pamiec: znikaja dokumenty, ktorych portal juz nie zwraca.
            self._docs[number] = {calc.doc_key(i): i for i in fetched}
            self._last_full[number] = now
        else:
            self._docs[number].update((calc.doc_key(i), i) for i in fetched)
        docs = calc.sort_newest_first(list(self._docs[number].values()))
        if full:
            await self._import_statistics(number, docs)
        return docs

    async def _billings(self, number: str, docs: list) -> dict[str, dict]:
        """Okres i kWh z PDF kazdej faktury (raz na fakture, wynik w archiwum)."""
        known: dict[str, dict] = dict((self._archive or {}).get(f"rozliczenia_{number}", {}))
        folder = self.hass.config.path("energa24", "faktury")
        for inv in calc.of_type(docs, calc.TYPE_INVOICE):
            key = calc.doc_key(inv)
            if key in known or not inv.dms_id:
                continue
            safe = re.sub(r"[^A-Za-z0-9_-]+", "_", str(inv.invoice_number or key))
            path = os.path.join(folder, f"{safe}.pdf")
            try:
                if await self.hass.async_add_executor_job(os.path.exists, path):
                    data = await self.hass.async_add_executor_job(_read_bytes, path)
                else:
                    data = await self.client.download_invoice(number, str(inv.dms_id))
                    await self.hass.async_add_executor_job(_write_bytes, folder, path, data)
                info = await self.hass.async_add_executor_job(pdftext.billing_info, data)
            except EnergaAuthError:
                raise
            except Exception as err:  # noqa: BLE001 - jedna faktura nie zatrzymuje reszty
                _LOGGER.debug("Energa: nie odczytano faktury (%s)", type(err).__name__)
                continue
            # Zapamietujemy tez brak danych (np. faktura bez zuzycia), zeby nie pobierac jej ponownie.
            known[key] = {"numer": inv.invoice_number, "kwota": round(calc.amount(inv), 2),
                          **({"od": info["od"].isoformat(), "do": info["do"].isoformat(), "kwh": info["kwh"]} if info else {})}
        return known

    async def _import_statistics(self, number: str, docs: list) -> None:
        try:
            if self._archive is None:
                self._archive = await self._store.async_load() or {}
            self._archive[number] = stats.merge_archive(self._archive.get(number, {}), docs)
            await self._store.async_save(self._archive)
            stats.import_statistics(self.hass, number, self._archive[number])
            stats.import_billing_statistics(self.hass, number, self.monthly(number))
        except Exception as err:  # noqa: BLE001 - wykres nie moze zatrzymac czujnikow
            _LOGGER.warning("Energa: import statystyk nieudany (%s)", type(err).__name__)
        self._start_billings(number, docs)

    def _start_billings(self, number: str, docs: list) -> None:
        """PDF faktur w tle: pierwsze pobranie (setki PDF) nie blokuje konfiguracji ani startu HA."""
        task = self._billing_tasks.get(number)
        if task is not None and not task.done():
            return
        coro = self._billings_in_background(number, docs)
        name = f"energa24_rozliczenia_{number}"
        if self.config_entry is None:
            self._billing_tasks[number] = self.hass.async_create_background_task(coro, name)
        else:
            self._billing_tasks[number] = self.config_entry.async_create_background_task(self.hass, coro, name)

    async def _billings_in_background(self, number: str, docs: list) -> None:
        try:
            billings = await self._billings(number, docs)
        except EnergaAuthError:
            # Sesja wygasla w trakcie: kolejne odswiezenie zaloguje sie ponownie i wznowi odczyt.
            _LOGGER.debug("Energa: odczyt rozliczen przerwany (sesja)")
            return
        except Exception as err:  # noqa: BLE001 - brak kWh nie zatrzymuje wykresu kosztow
            _LOGGER.warning("Energa: odczyt rozliczen z faktur nieudany (%s)", type(err).__name__)
            return
        try:
            if self._archive is None:
                self._archive = await self._store.async_load() or {}
            self._archive[f"rozliczenia_{number}"] = billings
            await self._store.async_save(self._archive)
            stats.import_billing_statistics(self.hass, number, self.monthly(number))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Energa: import statystyk nieudany (%s)", type(err).__name__)
            return
        if self.data and number in self.data:
            self.data[number]["miesiace"] = self.monthly(number)
            self.async_update_listeners()

    async def async_full_refresh(self) -> None:
        """Na zadanie: pelna historia (wszystkie dokumenty, PDF, statystyki) od razu, bez czekania na dobe."""
        self._last_full.clear()
        await self.async_refresh()

    def monthly(self, number: str) -> list[dict]:
        """Miesieczne kWh i koszt z rozliczen faktur (cala historia z archiwum)."""
        billings = [b for b in ((self._archive or {}).get(f"rozliczenia_{number}", {}) or {}).values() if "od" in b]
        return calc.allocate_monthly(billings)

    async def _fetch_all(self) -> dict[str, dict[str, Any]]:
        if not self._logged_in:
            await self.client.login()
            self._logged_in = True
        now = dt_util.now()
        data: dict[str, dict[str, Any]] = {}
        last_err: Exception | None = None
        for account in self.client.accounts:
            number = account.account_number
            try:
                data[number] = {
                    "account": account,
                    "balance": await self.client.get_balance(number),
                    "invoices": await self._fetch_documents(number, now),
                }
                data[number]["miesiace"] = self.monthly(number)
            except EnergaAuthError:
                raise
            except (EnergaError, aiohttp.ClientError, TimeoutError, KeyError, ValueError, TypeError) as err:
                # Blad jednego konta (np. gazowego) nie wylacza pozostalych.
                last_err = err
        if not data and last_err is not None:
            raise last_err
        return data

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        try:
            try:
                return await self._fetch_all()
            except EnergaAuthError:
                if not self._logged_in:
                    raise
                # Sesja mogla wygasnac po stronie portalu: jedno ponowne logowanie, na nowej sesji.
                self._logged_in = False
                await self.client.close()
                return await self._fetch_all()
        except EnergaAuthError as err:
            self._logged_in = False
            raise ConfigEntryAuthFailed("Energa odrzucila logowanie") from err
        except (EnergaError, aiohttp.ClientError, TimeoutError, KeyError, ValueError, TypeError) as err:
            self._logged_in = False
            # Bez tresci wyjatku: nie ryzykujemy wypisania adresow z parametrami.
            raise UpdateFailed(f"Blad pobierania danych Energa: {type(err).__name__}") from err


def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


def _write_bytes(folder: str, path: str, data: bytes) -> None:
    os.makedirs(folder, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
