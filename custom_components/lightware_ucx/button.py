"""Buttons: one-shot LW3 methods."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import MGMT, VIDEO
from .entity import UCXEntity, add_entities
from .hub import UCXHub


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    hub: UCXHub = entry.runtime_data
    ents = [
        MethodButton(hub, f"switch_all_{i}", f"{hub.port_name('video', i)} to all outputs",
                     f"{VIDEO}/XP:switchAll", i, icon="mdi:monitor-multiple")
        for i in hub.video_inputs
    ]
    ents += [
        MethodButton(hub, f"dp_relink_{i}", f"{hub.port_name('video', i)} restart link training",
                     f"{VIDEO}/{i}/DP:restartLinkTraining", category=EntityCategory.DIAGNOSTIC,
                     enabled=False, icon="mdi:link-variant")
        for i in hub.dp_inputs
    ]
    ents += [
        MethodButton(hub, "identify", "Identify", f"{MGMT}/UI:identifyMe",
                     category=EntityCategory.DIAGNOSTIC, device_class=ButtonDeviceClass.IDENTIFY),
        MethodButton(hub, "wake", "Wake from dark mode", f"{MGMT}/UI/DARKMODE:wake",
                     category=EntityCategory.CONFIG, icon="mdi:brightness-7"),
        MethodButton(hub, "restart", "Restart", "/V1/SYS:restart",
                     category=EntityCategory.CONFIG, device_class=ButtonDeviceClass.RESTART),
    ]
    add_entities(hass, entry, "button", ents, async_add_entities)


class MethodButton(UCXEntity, ButtonEntity):
    def __init__(self, hub, key, name, method, args="", category=None, enabled=True,
                 device_class=None, icon=None):
        super().__init__(hub, key, name, [])
        self._method, self._args = method, args
        self._attr_entity_category = category
        self._attr_entity_registry_enabled_default = enabled
        self._attr_device_class = device_class
        if icon:
            self._attr_icon = icon

    @property
    def available(self) -> bool:
        return self.hub.available

    async def async_press(self) -> None:
        await self.hub.async_call(self._method, self._args)
