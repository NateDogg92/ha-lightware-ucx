"""Diagnostics download: model choice, discovered ports and the full LW3 state mirror."""

from __future__ import annotations

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .hub import UCXHub

import re

TO_REDACT = {CONF_HOST}
# LW3 properties that identify the unit or the network it is on.
_SENSITIVE = re.compile(
    r"^/V1/MANAGEMENT/NETWORK|^/EXPERIMENTAL/MANAGEMENT/NETWORK|SerialNumber|Mac|IpAddress|Gateway|Dns"
    r"|HostName|DeviceLabel|/LABEL\.|DeviceDescriptor|SysLocation|/AUTH", re.IGNORECASE)


def _redact_state(state: dict) -> dict:
    return {k: ("**REDACTED**" if _SENSITIVE.search(k) else v) for k, v in state.items()}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry) -> dict:
    hub: UCXHub = entry.runtime_data
    return {
        "entry": async_redact_data({"data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT),
        "model": {"chosen": hub.model, "detected": hub.detected_model, "info": hub.model_info},
        "connected": hub.available,
        "ports": {
            "video_inputs": hub.video_inputs, "video_outputs": hub.video_outputs,
            "usb_hosts": hub.usb_hosts, "usbc_ports": hub.usbc_ports, "audio_inputs": hub.audio_inputs,
            "ethernet": hub.ethernet_ports, "gpio": hub.gpio_ports,
            "ocs": hub.has_ocs, "dante_in": hub.has_dante_in, "dante_addon": hub.has_dante_addon,
        },
        "state": _redact_state(hub.state),
    }
