from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import CiderClient, CiderError
from .const import (
    CONF_APP_TOKEN,
    CONF_HOSTS,
    CONF_PORT,
    CONF_USE_SSL,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def parse_hosts(host_string: str) -> list[str]:
    """Parse a comma separated string of hosts into a list of hosts."""
    return [host.strip() for host in host_string.split(",") if host.strip()]


STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_APP_TOKEN): str,
        vol.Optional(CONF_PORT, default=DEFAULT_PORT): str,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
        vol.Optional(CONF_USE_SSL, default=False): bool,
    }
)


async def validate_input(
    hass, hosts: list[str], app_token: str, port: str, use_ssl: bool
) -> bool:
    """Verify the same playback access used during polling."""
    client = CiderClient(async_get_clientsession(hass), hosts, port, app_token, use_ssl)
    try:
        await client.snapshot()
    except CiderError as err:
        _LOGGER.debug("Cider connection test failed: %s", err)
        return False
    return True


class CiderConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Cider Media Player."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors = {}

        if user_input is not None:
            try:
                hosts = parse_hosts(user_input[CONF_HOST])
                if not hosts:
                    errors["base"] = "cannot_connect"
                else:
                    valid = await validate_input(
                        self.hass,
                        hosts,
                        user_input[CONF_APP_TOKEN],
                        user_input.get(CONF_PORT, DEFAULT_PORT),
                        user_input.get(CONF_USE_SSL, False),
                    )
                    if valid:
                        # Check if this host is already configured
                        await self.async_set_unique_id(f"{DOMAIN}_{hosts[0]}")
                        self._abort_if_unique_id_configured()

                        return self.async_create_entry(
                            title=user_input.get(CONF_NAME, DEFAULT_NAME),
                            data={
                                CONF_HOST: hosts[0],
                                CONF_HOSTS: hosts,
                                CONF_APP_TOKEN: user_input[CONF_APP_TOKEN],
                                CONF_PORT: user_input.get(CONF_PORT, DEFAULT_PORT),
                                CONF_NAME: user_input.get(CONF_NAME, DEFAULT_NAME),
                                CONF_USE_SSL: user_input.get(CONF_USE_SSL, False),
                            },
                        )
                    errors["base"] = "cannot_connect"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected error during Cider setup")
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the reconfigure flow."""
        if "entry_id" in self.context:
            return await self.async_step_reconfigure(user_input)
        return await self.async_step_user(user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle reconfiguration."""
        entry = self.hass.config_entries.async_get_entry(self.context.get("entry_id"))

        if not entry:
            return self.async_abort(reason="reconfigure_failed")

        errors = {}

        if user_input is not None:
            try:
                hosts = parse_hosts(user_input[CONF_HOST])
                if not hosts:
                    errors["base"] = "cannot_connect"
                else:
                    valid = await validate_input(
                        self.hass,
                        hosts,
                        user_input[CONF_APP_TOKEN],
                        user_input.get(CONF_PORT, DEFAULT_PORT),
                        user_input.get(CONF_USE_SSL, False),
                    )
                    if valid:
                        self.hass.config_entries.async_update_entry(
                            entry,
                            data={
                                CONF_HOST: hosts[0],
                                CONF_HOSTS: hosts,
                                CONF_APP_TOKEN: user_input[CONF_APP_TOKEN],
                                CONF_PORT: user_input.get(CONF_PORT, DEFAULT_PORT),
                                CONF_NAME: user_input.get(CONF_NAME, DEFAULT_NAME),
                                CONF_USE_SSL: user_input.get(CONF_USE_SSL, False),
                            },
                        )
                        await self.hass.config_entries.async_reload(entry.entry_id)
                        return self.async_abort(reason="reconfigure successful")
                    errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during Cider reconfiguration")
                errors["base"] = "unknown"

        current_hosts = entry.data.get(CONF_HOSTS, [entry.data[CONF_HOST]])

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=", ".join(current_hosts)): str,
                    vol.Required(
                        CONF_APP_TOKEN, default=entry.data[CONF_APP_TOKEN]
                    ): str,
                    vol.Optional(
                        CONF_PORT, default=entry.data.get(CONF_PORT, DEFAULT_PORT)
                    ): str,
                    vol.Optional(
                        CONF_NAME, default=entry.data.get(CONF_NAME, DEFAULT_NAME)
                    ): str,
                    vol.Optional(
                        CONF_USE_SSL, default=entry.data.get(CONF_USE_SSL, False)
                    ): bool,
                }
            ),
            errors=errors,
        )
