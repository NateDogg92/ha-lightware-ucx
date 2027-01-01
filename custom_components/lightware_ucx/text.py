"""Text: the Dante input's device name (UCX-4x3-HC40-BD)."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import AUDIO
from .entity import UCXEntity, add_entities
from .hub import UCXHub
from .lw3 import escape


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    hub: UCXHub = entry.runtime_data
    ents = []
    if hub.has_dante_in:
        ents.append(PropText(hub, "dante_in_name", "Dante input name", f"{AUDIO}/DANTE_IN.DeviceDescriptor"))
    add_entities(hass, entry, "text", (e for e in ents if e._props[0] in hub.state), async_add_entities)


class PropText(UCXEntity, TextEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:rename"
    _attr_native_max = 64

    def __init__(self, hub, key, name, prop):
        super().__init__(hub, key, name, [prop])
        self._prop = prop

    @property
    def native_value(self) -> str | None:
        return self.hub.get(self._prop)

    async def async_set_value(self, value: str) -> None:
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ServiceValidationError("Control characters (line breaks, tabs) aren't allowed")
        await self.hub.async_set(self._prop, escape(value))
