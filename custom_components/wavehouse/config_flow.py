"""Setup of wavehouse in the Home Assistant UI: address and API key."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import WavehouseAuthError, WavehouseClient, WavehouseConnectionError, WavehouseError, normalize_url
from .const import CONF_KEY, DOMAIN

USER_SCHEMA = vol.Schema({vol.Required(CONF_URL): str, vol.Required(CONF_KEY): str})
REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_KEY): str})


class WavehouseConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds one wavehouse user."""

    VERSION = 1

    async def _check(self, url: str, key: str) -> tuple[dict | None, dict[str, str]]:
        """The answer of GET /me, or the form errors."""
        client = WavehouseClient(async_get_clientsession(self.hass), url, key.strip())
        try:
            return await client.me(), {}
        except WavehouseAuthError:
            return None, {"base": "invalid_auth"}
        except (WavehouseConnectionError, WavehouseError):
            return None, {"base": "cannot_connect"}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url, key = normalize_url(user_input[CONF_URL]), user_input[CONF_KEY].strip()
            me, errors = await self._check(url, key)
            if me is not None:
                user = me["user"]
                await self.async_set_unique_id(f"{url}|{user['id']}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"wavehouse ({user['username']})", data={CONF_URL: url, CONF_KEY: key}
                )
        return self.async_show_form(
            step_id="user", data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input), errors=errors
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            key = user_input[CONF_KEY].strip()
            me, errors = await self._check(entry.data[CONF_URL], key)
            if me is not None:
                if entry.unique_id != f"{entry.data[CONF_URL]}|{me['user']['id']}":
                    return self.async_abort(reason="wrong_user")
                return self.async_update_reload_and_abort(entry, data_updates={CONF_KEY: key})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            errors=errors,
            description_placeholders={"url": entry.data[CONF_URL]},
        )
