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

PLATFORMS = [Platform.SENSOR, Platform.BUTTON]
PANEL = "energa24"
PANEL_JS = "/energa24_static/energa24-panel.js"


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
    if not hass.services.has_service("energa24", "pobierz_historie"):
        hass.services.async_register("energa24", "pobierz_historie", _make_full_refresh_service(hass))
    await _register_panel(hass)
    return True


async def _register_panel(hass: HomeAssistant) -> None:
    """Panel 'Energa 24' w menu bocznym: wykres kosztow i zuzycia z calej historii."""
    if hass.data.get("energa24_panel"):
        return
    from homeassistant.components import panel_custom
    from homeassistant.components.http import StaticPathConfig

    js = pathlib.Path(__file__).parent / "frontend" / "energa24-panel.js"
    if not hass.data.get("energa24_static"):
        # Sciezka statyczna zostaje do restartu HA (aiohttp nie pozwala jej zarejestrowac drugi raz).
        await hass.http.async_register_static_paths([StaticPathConfig(PANEL_JS, str(js), False)])
        hass.data["energa24_static"] = True
    version = (await hass.async_add_executor_job(js.stat)).st_mtime_ns
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL,
        webcomponent_name="energa24-panel",
        sidebar_title="Energa 24",
        sidebar_icon="mdi:receipt-text-outline",
        module_url=f"{PANEL_JS}?v={version}",
        require_admin=False,
        config={},
    )
    hass.data["energa24_panel"] = True


def _make_full_refresh_service(hass: HomeAssistant):
    """Pobiera od razu cala historie (dokumenty, PDF, kWh, statystyki) dla wszystkich kont."""

    async def _refresh(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_entries("energa24"):
            coordinator = getattr(entry, "runtime_data", None)
            if coordinator is not None:
                await coordinator.async_full_refresh()

    return _refresh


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
        others = [e for e in hass.config_entries.async_entries("energa24") if e.entry_id != entry.entry_id and getattr(e, "runtime_data", None)]
        if not others and hass.data.pop("energa24_panel", None):
            from homeassistant.components import frontend

            frontend.async_remove_panel(hass, PANEL)
    return unloaded
