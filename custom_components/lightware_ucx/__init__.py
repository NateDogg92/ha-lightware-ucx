"""Lightware UCX (LW3 over TCP) integration."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError, ServiceValidationError, Unauthorized, UnknownUser
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers import entity_registry as er, issue_registry as ir

from .const import CONF_ADVANCED, CONF_MODEL, CONF_OCS, DOMAIN, PLATFORMS, model_base
from .hub import UCXHub
from .lw3 import DEFAULT_PORT, LW3Error

type UCXConfigEntry = ConfigEntry[UCXHub]

ATTR_ENTRY = "config_entry_id"
SWITCH_SCHEMA = vol.Schema({
    vol.Optional(ATTR_ENTRY): cv.string,
    vol.Required("input"): cv.string,
    vol.Optional("output"): cv.string,
})
TOGGLE_SCHEMA = vol.Schema({
    vol.Optional(ATTR_ENTRY): cv.string,
    vol.Exclusive("inputs", "mode"): vol.All(cv.ensure_list, [cv.string], vol.Length(min=1)),
    # Each layout maps output -> input, e.g. [{O1: I1, O2: I3}, {O1: I2, O2: I4}].
    vol.Exclusive("layouts", "mode"): vol.All(cv.ensure_list, [{cv.string: cv.string}], vol.Length(min=1)),
})
ROUTE_SCHEMA = vol.Schema({
    vol.Optional(ATTR_ENTRY): cv.string,
    # LW3-style list, e.g. "I1:O1;I3:O2"; "0:O1" disconnects an output.
    vol.Required("routes"): cv.string,
})
COMMAND_SCHEMA = vol.Schema({
    vol.Optional(ATTR_ENTRY): cv.string,
    vol.Required("command"): cv.string,
})


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    # Registered once at startup rather than per entry, so the services exist
    # (and automations / the desk panel validate) even while the UCX is offline.
    _register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: UCXConfigEntry) -> bool:
    hub = UCXHub(hass, entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT))
    hub.model = entry.options.get(CONF_MODEL)
    hub.ocs_connected = entry.options.get(CONF_OCS, False)
    try:
        await hub.async_start()
    except (OSError, TimeoutError, LW3Error) as exc:
        await hub.async_stop()
        raise ConfigEntryNotReady(f"Cannot reach {entry.data[CONF_HOST]}: {exc}") from exc
    hub.name = entry.title
    hub.show_advanced = entry.options.get(CONF_ADVANCED, False)
    hub.ocs_connected = entry.options.get(CONF_OCS, False)
    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    _check_model(hass, entry, hub)
    return True


def _check_model(hass: HomeAssistant, entry: UCXConfigEntry, hub: UCXHub) -> None:
    """Raise a Repairs issue if the chosen model doesn't match what the device reports."""
    issue_id = f"model_mismatch_{entry.entry_id}"
    detected = model_base(hub.detected_model)
    if hub.model and detected and model_base(hub.model) != detected:
        ir.async_create_issue(
            hass, DOMAIN, issue_id, is_fixable=False, severity=ir.IssueSeverity.WARNING,
            translation_key="model_mismatch",
            translation_placeholders={"chosen": hub.model, "detected": hub.detected_model, "name": entry.title},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


async def _async_options_updated(hass: HomeAssistant, entry: UCXConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: UCXConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.async_stop()
    return ok


def _hub(hass: HomeAssistant, call: ServiceCall) -> UCXHub:
    entries = [e for e in hass.config_entries.async_loaded_entries(DOMAIN)]
    if wanted := call.data.get(ATTR_ENTRY):
        entries = [e for e in entries if e.entry_id == wanted]
    if not entries:
        raise HomeAssistantError("No Lightware UCX is connected right now (offline or still starting)")
    if len(entries) > 1:
        raise ServiceValidationError("Several Lightware UCX devices are loaded - specify config_entry_id")
    return entries[0].runtime_data


async def _check_control(hass: HomeAssistant, call: ServiceCall, hub: UCXHub, outputs) -> None:
    """Routing services change what the output/USB selects control, so apply the
    same rule as the entities: a non-admin user needs control permission on the
    source select of every output the call would change. Automations and scripts
    (no user on the context) are not restricted."""
    if not call.context.user_id:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context)
    if user.is_admin:
        return
    registry = er.async_get(hass)
    for out in outputs:
        key = "usb_H1_source" if out == "H1" else f"video_{out}_source"
        entity_id = registry.async_get_entity_id("select", DOMAIN, f"{hub.serial}_{key}")
        if not entity_id or not user.permissions.check_entity(entity_id, POLICY_CONTROL):
            raise Unauthorized(context=call.context, entity_id=entity_id, permission=POLICY_CONTROL)


def _register_services(hass: HomeAssistant) -> None:
    async def switch_video(call: ServiceCall) -> None:
        hub = _hub(hass, call)
        try:
            inp = hub.resolve_video_input(call.data["input"])
            out = hub.resolve_video_output(call.data["output"]) if "output" in call.data else None
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        await _check_control(hass, call, hub, [out] if out else hub.video_outputs)
        try:
            await hub.switch_video(inp, out)
        except (LW3Error, ConnectionError, TimeoutError) as exc:
            raise HomeAssistantError(f"Switch failed: {exc}") from exc

    async def route(call: ServiceCall) -> None:
        hub = _hub(hass, call)
        try:
            layout = hub.parse_routes(call.data["routes"])
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        await _check_control(hass, call, hub, layout)
        try:
            await hub.apply_layout(layout)
        except (LW3Error, ConnectionError, TimeoutError) as exc:
            raise HomeAssistantError(f"Switch failed: {exc}") from exc

    async def toggle_video(call: ServiceCall) -> ServiceResponse:
        hub = _hub(hass, call)
        try:
            if "layouts" in call.data:
                layouts = [hub.parse_routes(";".join(f"{i}:{o}" for o, i in lay.items()))
                           for lay in call.data["layouts"]]
            else:
                inputs = [hub.resolve_video_input(i) for i in call.data.get("inputs", ["I1", "I2"])]
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        affected = {o for lay in layouts for o in lay} if "layouts" in call.data else set(hub.video_outputs)
        await _check_control(hass, call, hub, affected)
        try:
            if "layouts" in call.data:
                n = await hub.toggle_layouts(layouts)
                return {"layout": n + 1, "routes": layouts[n]}
            chosen = await hub.toggle_video(inputs)
        except (LW3Error, ConnectionError, TimeoutError) as exc:
            raise HomeAssistantError(f"Switch failed: {exc}") from exc
        return {"input": chosen, "name": hub.port_name("video", chosen)}

    async def send_command(call: ServiceCall) -> ServiceResponse:
        # Raw LW3 can restart/factory-reset the device or change its network
        # settings, so only admins (or automations/scripts, which have no user).
        if call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(context=call.context)
        hub = _hub(hass, call)
        try:
            resp = await hub.client.request(call.data["command"])
        except ValueError as exc:
            raise ServiceValidationError(str(exc)) from exc
        except (ConnectionError, TimeoutError) as exc:
            raise HomeAssistantError(str(exc)) from exc
        return {"response": resp.lines}

    hass.services.async_register(DOMAIN, "switch_video", switch_video, SWITCH_SCHEMA)
    hass.services.async_register(DOMAIN, "route", route, ROUTE_SCHEMA)
    hass.services.async_register(DOMAIN, "toggle_video", toggle_video, TOGGLE_SCHEMA,
                                 supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "send_command", send_command, COMMAND_SCHEMA,
                                 supports_response=SupportsResponse.ONLY)
