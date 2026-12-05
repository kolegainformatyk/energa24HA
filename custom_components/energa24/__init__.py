"""Energa 24: koszty z faktur portalu 24.energa.pl."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall

import logging
import pathlib
import re

from .const import CONF_USE_ORLENID
from .coordinator import Energa24Coordinator
from .vendor_energa import EnergaClient

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = EnergaClient(
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        use_orlenid=entry.data.get(CONF_USE_ORLENID, False),
    )
    coordinator = Energa24Coordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
    except BaseException:
        await client.close()
        raise
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if not hass.services.has_service("energa24", "pobierz_faktury"):
        hass.services.async_register("energa24", "pobierz_faktury", _make_download_service(hass))
    return True


_LOGGER = logging.getLogger(__name__)


def _make_download_service(hass: HomeAssistant):
    """Zapisuje PDF faktur (i rachunki strukturalne) do /config/energa24/faktury/ - tylko lokalnie."""

    async def _download(call: ServiceCall) -> None:
        folder = hass.config.path("energa24", "faktury")
        await hass.async_add_executor_job(lambda: __import__("os").makedirs(folder, exist_ok=True))
        saved = 0
        for entry in hass.config_entries.async_entries("energa24"):
            coordinator = getattr(entry, "runtime_data", None)
            if coordinator is None:
                continue
            for number, docs in coordinator._docs.items():
                for inv in docs.values():
                    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", str(inv.invoice_number or inv.document_id))
                    for suffix, dms in (("pdf", inv.dms_id), ("struktura", (inv.raw or {}).get("structuredBillDMSId"))):
                        if not dms:
                            continue
                        path = f"{folder}/{safe}.{suffix}"
                        if await hass.async_add_executor_job(__import__("os").path.exists, path):
                            continue
                        try:
                            data = await coordinator.client.download_invoice(number, str(dms))
                        except Exception as err:  # noqa: BLE001
                            _LOGGER.warning("Energa: nie pobrano %s (%s)", safe, type(err).__name__)
                            continue
                        await hass.async_add_executor_job(pathlib.Path(path).write_bytes, data)
                        saved += 1
        _LOGGER.info("Energa: zapisano %s plikow w %s", saved, folder)

    return _download


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.close()
    return unloaded
