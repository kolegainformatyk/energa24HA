"""Przycisk Energa 24: pobierz cala historie teraz."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import Energa24Coordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: Energa24Coordinator = entry.runtime_data
    accounts = list(coordinator.data)
    async_add_entities(FullHistoryButton(coordinator, number, len(accounts) > 1) for number in accounts)


class FullHistoryButton(ButtonEntity):
    _attr_icon = "mdi:cloud-download-outline"

    def __init__(self, coordinator: Energa24Coordinator, account_number: str, several_accounts: bool) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{DOMAIN}_{account_number}_pobierz_historie"
        self._attr_name = "Energa pobierz całą historię" + (f" {account_number}" if several_accounts else "")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, account_number)},
            name=f"Energa konto {account_number}",
            manufacturer="Energa",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_press(self) -> None:
        await self._coordinator.async_full_refresh()
