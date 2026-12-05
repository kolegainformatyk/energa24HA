"""Koordynator: saldo i faktury z portalu 24.energa.pl co 6 godzin."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import calc
from .const import (
    DOMAIN,
    HISTORY_DAYS,
    INVOICE_MAX_PAGES,
    INVOICE_PAGE_SIZE,
    UPDATE_INTERVAL,
)
from .vendor_energa import EnergaAuthError, EnergaClient, EnergaError

_LOGGER = logging.getLogger(__name__)


async def fetch_invoices(client: EnergaClient, account_number: str, today) -> list:
    """Faktury z ostatnich 24 miesiecy, wszystkie strony, bez duplikatow."""
    date_from = today - timedelta(days=HISTORY_DAYS)
    seen: dict[str, Any] = {}
    for page in range(INVOICE_MAX_PAGES):
        batch = await client.get_invoices(
            account_number,
            date_from=date_from,
            date_to=today,
            page=page,
            size=INVOICE_PAGE_SIZE,
        )
        before = len(seen)
        for inv in batch:
            seen.setdefault(inv.document_id or inv.invoice_number, inv)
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

    async def _fetch_all(self) -> dict[str, dict[str, Any]]:
        if not self._logged_in:
            await self.client.login()
            self._logged_in = True
        today = dt_util.now().date()
        data: dict[str, dict[str, Any]] = {}
        last_err: Exception | None = None
        for account in self.client.accounts:
            number = account.account_number
            try:
                data[number] = {
                    "account": account,
                    "balance": await self.client.get_balance(number),
                    "invoices": await fetch_invoices(self.client, number, today),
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
