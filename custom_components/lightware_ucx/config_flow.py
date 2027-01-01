"""Config flow for Lightware UCX."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback

from .const import CONF_ADVANCED, CONF_MODEL, CONF_OCS, DOMAIN, MODEL_CHOICES, MODELS, model_base
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SelectSelectorMode
from .lw3 import DEFAULT_PORT, LW3Client


async def _probe(host: str, port: int) -> dict[str, str]:
    client = LW3Client(host, port)
    try:
        await client._open()  # one-shot: no supervisor/reconnect needed here
        info = (await client.get("/.*")).properties
        info.update((await client.get("/V1/MANAGEMENT/LABEL.DeviceLabel")).properties)
        return info
    finally:
        await client.close()


class UCXConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return UCXOptionsFlow()

    async def async_step_model(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which UCX this is: pre-selected from what the device reports; LCC isn't reported, so pick it here."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._title,
                data={CONF_HOST: self._user[CONF_HOST], CONF_PORT: self._user[CONF_PORT]},
                options={CONF_MODEL: user_input[CONF_MODEL], CONF_OCS: user_input[CONF_OCS], CONF_ADVANCED: False},
            )
        return self.async_show_form(
            step_id="model",
            data_schema=_model_schema(_default_model(self._detected), False),
            description_placeholders={"detected": self._detected or "unknown"},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                info = await _probe(user_input[CONF_HOST], user_input[CONF_PORT])
            except (OSError, TimeoutError, ConnectionError):
                errors["base"] = "cannot_connect"
            else:
                if not info.get("/.ProductName", "").startswith("UCX"):
                    errors["base"] = "not_ucx"
                else:
                    await self.async_set_unique_id(info["/.SerialNumber"])
                    self._abort_if_unique_id_configured(updates={CONF_HOST: user_input[CONF_HOST]})
                    self._user = user_input
                    self._detected = info.get("/.ProductName", "")
                    self._title = (user_input.get(CONF_NAME) or "").strip() or _default_title(info)
                    return await self.async_step_model()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
                    vol.Optional(CONF_NAME): str,
                }),
                user_input,
            ),
            errors=errors,
        )


def _model_schema(default_model: str, ocs: bool) -> vol.Schema:
    return vol.Schema({
        vol.Required(CONF_MODEL, default=default_model): SelectSelector(SelectSelectorConfig(
            options=MODEL_CHOICES, mode=SelectSelectorMode.DROPDOWN, sort=False)),
        vol.Required(CONF_OCS, default=ocs): bool,
    })


def _default_title(info: dict[str, str]) -> str:
    """No name given: the label set on the UCX itself, unless it's the factory one
    ("LW_<product>_<serial>"), else "Lightware <product>"."""
    label = info.get("/V1/MANAGEMENT/LABEL.DeviceLabel", "").strip()
    if label and not label.startswith("LW_"):
        return label
    return f"Lightware {info.get('/.ProductName', 'UCX')}"


def _default_model(detected: str) -> str:
    return detected if detected in MODEL_CHOICES else ("UCX-4x2-HC30" if not detected else MODEL_CHOICES[0])


class UCXOptionsFlow(OptionsFlow):
    """Model, occupancy sensor and advanced (port-level, diagnostic) entities."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        opts = self.config_entry.options
        hub = getattr(self.config_entry, "runtime_data", None)
        detected = hub.detected_model if hub else ""
        schema = _model_schema(opts.get(CONF_MODEL) or _default_model(detected), opts.get(CONF_OCS, False)).extend({
            vol.Required(CONF_ADVANCED, default=opts.get(CONF_ADVANCED, False)): bool,
        })
        return self.async_show_form(step_id="init", data_schema=schema,
                                    description_placeholders={"detected": detected or "unknown"})
