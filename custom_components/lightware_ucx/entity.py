"""Shared entity base."""

from __future__ import annotations

import re
from collections.abc import Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ADVANCED_KEYS, DOMAIN
from .hub import UCXHub

_ADVANCED = re.compile("|".join(f"(?:{k})" for k in ADVANCED_KEYS))


def add_entities(hass: HomeAssistant, entry: ConfigEntry, domain: str,
                 entities: Iterable["UCXEntity"], async_add_entities: AddEntitiesCallback) -> None:
    """Add entities, leaving out advanced ones unless the option is on.

    Advanced entities that were created earlier (option since turned off)
    are removed from the registry so they don't linger as "unavailable".
    """
    hub: UCXHub = entry.runtime_data
    keep, registry = [], er.async_get(hass)
    for e in entities:
        key = e.unique_id.removeprefix(f"{hub.serial}_")
        advanced = not e.entity_registry_enabled_default or _ADVANCED.fullmatch(key)
        if advanced and not hub.show_advanced:
            if entity_id := registry.async_get_entity_id(domain, DOMAIN, e.unique_id):
                registry.async_remove(entity_id)
            continue
        if advanced:
            # Shown on request: enable them rather than leave them switched off
            # (including ones the integration registered as disabled earlier).
            e._attr_entity_registry_enabled_default = True
            entity_id = registry.async_get_entity_id(domain, DOMAIN, e.unique_id)
            if entity_id and (reg := registry.async_get(entity_id)) and reg.disabled_by is er.RegistryEntryDisabler.INTEGRATION:
                registry.async_update_entity(entity_id, disabled_by=None)
        keep.append(e)
    async_add_entities(keep)


class UCXEntity(Entity):
    """An entity backed by one or more LW3 properties (push-updated)."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hub: UCXHub, key: str, name: str, props: list[str]) -> None:
        self.hub = hub
        self._props = props
        self._attr_name = name
        self._attr_unique_id = f"{hub.serial}_{key}"
        s = hub.state
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hub.serial)},
            manufacturer=s.get("/.ManufacturerName", "Lightware"),
            model=hub.model or s.get("/.ProductName"),
            hw_version=s.get("/V1/MANAGEMENT/UID.HwVersion"),
            model_id=s.get("/.PartNumber"),
            serial_number=hub.serial,
            sw_version=s.get("/.PackageVersion"),
            name=hub.name,
            configuration_url=f"https://{hub.client.host}/",
        )

    @property
    def available(self) -> bool:
        return self.hub.available and all(p in self.hub.state for p in self._props[:1])

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hub.listen(self._props, self.async_write_ha_state))
