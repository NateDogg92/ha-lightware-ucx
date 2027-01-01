"""Numbers: analog audio volume/balance, dark mode delay."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import AUDIO, MGMT
from .entity import UCXEntity, add_entities
from .hub import UCXHub


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    hub: UCXHub = entry.runtime_data
    a = hub.audio_out or "O3"
    ents = [
        PropNumber(hub, "audio_volume", "Analog audio volume", f"{AUDIO}/{a}.VolumePercent", 0, 100, 1,
                   PERCENTAGE, icon="mdi:volume-high", fmt="{:.2f}"),
        PropNumber(hub, "audio_balance", "Analog audio balance", f"{AUDIO}/{a}.Balance", -100, 100, 1,
                   icon="mdi:scale-balance", category=EntityCategory.CONFIG),
        PropNumber(hub, "dark_mode_delay", "Dark mode delay", f"{MGMT}/UI/DARKMODE.Delay", 0, 3600, 1,
                   UnitOfTime.SECONDS, category=EntityCategory.CONFIG, mode=NumberMode.BOX),
    ]
    add_entities(hass, entry, "number", (e for e in ents if e._props[0] in hub.state), async_add_entities)


class PropNumber(UCXEntity, NumberEntity):
    def __init__(self, hub, key, name, prop, lo, hi, step, unit=None, icon=None, category=None,
                 mode=NumberMode.SLIDER, fmt="{:.0f}"):
        super().__init__(hub, key, name, [prop])
        self._prop, self._fmt = prop, fmt
        self._attr_native_min_value, self._attr_native_max_value, self._attr_native_step = lo, hi, step
        self._attr_native_unit_of_measurement = unit
        self._attr_entity_category = category
        self._attr_mode = mode
        if icon:
            self._attr_icon = icon

    @property
    def native_value(self) -> float | None:
        try:
            return float(self.hub.get(self._prop))
        except (TypeError, ValueError):
            return None

    async def async_set_native_value(self, value: float) -> None:
        await self.hub.async_set(self._prop, self._fmt.format(value))
