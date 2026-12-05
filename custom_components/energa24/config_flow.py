"""Konfiguracja Energa 24: login, haslo, OrlenID, probne logowanie."""
from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME

from .const import CONF_USE_ORLENID, DOMAIN
from .vendor_energa import EnergaAuthError, EnergaClient, EnergaError

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Required(CONF_USE_ORLENID, default=False): bool,
    }
)
REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_PASSWORD): str})


async def validate_login(username: str, password: str, use_orlenid: bool) -> str | None:
    """Probne logowanie. Zwraca klucz bledu albo None."""
    client = EnergaClient(username, password, use_orlenid=use_orlenid)
    try:
        await client.login()
        if not client.accounts:
            return "cannot_connect"
    except EnergaAuthError:
        return "invalid_auth"
    except (EnergaError, aiohttp.ClientError, TimeoutError):
        return "cannot_connect"
    except Exception as err:  # noqa: BLE001
        _LOGGER.error("Nieoczekiwany blad logowania Energa: %s", type(err).__name__)
        return "unknown"
    finally:
        await client.close()
    return None


class Energa24ConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()
            error = await validate_login(
                username, user_input[CONF_PASSWORD], user_input[CONF_USE_ORLENID]
            )
            if error is None:
                return self.async_create_entry(
                    title=f"Energa ({username})",
                    data={**user_input, CONF_USERNAME: username},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, {k: v for k, v in (user_input or {}).items() if k != CONF_PASSWORD}
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            error = await validate_login(
                entry.data[CONF_USERNAME],
                user_input[CONF_PASSWORD],
                entry.data.get(CONF_USE_ORLENID, False),
            )
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )
