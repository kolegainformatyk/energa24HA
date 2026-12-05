"""Koordynator: saldo i najnowsze dokumenty co 6 godzin, pelna historia co 24 godziny."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import calc, stats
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

    async def _import_statistics(self, number: str, docs: list) -> None:
        try:
            if self._archive is None:
                self._archive = await self._store.async_load() or {}
            self._archive[number] = stats.merge_archive(self._archive.get(number, {}), docs)
            await self._store.async_save(self._archive)
            stats.import_statistics(self.hass, number, self._archive[number])
        except Exception as err:  # noqa: BLE001 - wykres nie moze zatrzymac czujnikow
            _LOGGER.warning("Energa: import statystyk nieudany (%s)", type(err).__name__)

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
