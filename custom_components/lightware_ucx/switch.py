"""Switches: boolean LW3 properties (mute, lock, enables)."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import AUDIO, MGMT, USB, VIDEO
from .entity import UCXEntity, add_entities
from .hub import UCXHub


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    hub: UCXHub = entry.runtime_data
    ents: list[BoolSwitch] = []
    for p in hub.video_inputs + hub.video_outputs:
        n = hub.port_name("video", p)
        ents += [
            BoolSwitch(hub, f"video_{p}_mute", f"{n} video mute", f"{VIDEO}/XP/{p}.Mute", icon="mdi:video-off"),
            BoolSwitch(hub, f"video_{p}_lock", f"{n} video lock", f"{VIDEO}/XP/{p}.Lock",
                       EntityCategory.CONFIG, icon="mdi:lock"),
        ]
    for o in hub.video_outputs:
        ents.append(BoolSwitch(hub, f"video_{o}_embedded_audio_mute", f"{hub.port_name('video', o)} embedded audio mute",
                               f"{VIDEO}/{o}.EmbeddedAudioMute", icon="mdi:volume-off"))
    for p in hub.usb_hosts + ["H1"]:
        ents.append(BoolSwitch(hub, f"usb_{p}_lock", f"{hub.port_name('usb', p)} USB lock", f"{USB}/XP/{p}.Lock",
                               EntityCategory.CONFIG, enabled=False, icon="mdi:lock"))
    if hub.audio_out:
        a = hub.audio_out
        ents.append(BoolSwitch(hub, f"audio_{a}_mute", "Analog audio mute", f"{AUDIO}/{a}.Mute", icon="mdi:volume-off"))
    for i in hub.audio_inputs:
        ents.append(BoolSwitch(hub, f"audio_{i}_mute", f"{hub.port_name('audio', i)} audio mute",
                               f"{AUDIO}/XP/{i}.Mute", enabled=False, icon="mdi:volume-off"))
    for o in hub.video_outputs:
        ents.append(BoolSwitch(hub, f"audio_{o}_mute", f"{hub.port_name('video', o)} audio mute",
                               f"{AUDIO}/{o}.Mute", enabled=False, icon="mdi:volume-off"))
    for o in hub.video_outputs:
        for i in hub.video_inputs:
            ents.append(BoolSwitch(hub, f"autoselect_{o}_{i}", f"{hub.port_name('video', o)} autoselect includes {hub.port_name('video', i)}",
                                   f"{VIDEO}/AUTOSELECT/{o}/{i}.Included", EntityCategory.CONFIG, enabled=False))
    ents.append(BoolSwitch(hub, "dark_mode", "Dark mode", f"{MGMT}/UI/DARKMODE.Enable", EntityCategory.CONFIG,
                           icon="mdi:brightness-4"))
    for g in hub.gpio_ports:
        name = hub.state.get(f"/V1/MEDIA/GPIO/{g}.Name", g)
        ents.append(LevelSwitch(hub, f"gpio_{g}_output", f"{name} output", f"/V1/MEDIA/GPIO/{g}.Output",
                                EntityCategory.CONFIG, icon="mdi:electric-switch"))
    if hub.has_dante_addon:
        ents.append(BoolSwitch(hub, "dante_usb_sound_card", "Dante USB sound card", "/V1/SYS/BD_DANTE_ADDON.Enabled",
                               EntityCategory.CONFIG, icon="mdi:expansion-card"))
    # P1 is the control link Home Assistant talks over - never offer to disable it.
    for e in hub.ethernet_ports:
        if e == "P1":
            continue
        name = hub.state.get(f"/V1/MEDIA/ETHERNET/{e}.Name", e)
        ents.append(BoolSwitch(hub, f"eth_{e}_enabled", f"{name} enabled", f"/V1/MEDIA/ETHERNET/{e}.Enabled",
                               EntityCategory.CONFIG, enabled=False, icon="mdi:ethernet"))
    add_entities(hass, entry, "switch", (e for e in ents if e._props[0] in hub.state), async_add_entities)


class BoolSwitch(UCXEntity, SwitchEntity):
    def __init__(self, hub, key, name, prop, category=None, enabled=True, icon=None):
        super().__init__(hub, key, name, [prop])
        self._prop = prop
        self._attr_entity_category = category
        self._attr_entity_registry_enabled_default = enabled
        if icon:
            self._attr_icon = icon

    @property
    def is_on(self) -> bool | None:
        v = self.hub.get(self._prop)
        return None if v is None else v.lower() == "true"

    async def async_turn_on(self, **kwargs) -> None:
        await self.hub.async_set(self._prop, "true")

    async def async_turn_off(self, **kwargs) -> None:
        await self.hub.async_set(self._prop, "false")


class LevelSwitch(BoolSwitch):
    """A GPIO output: on = High, off = Low (only drives the pin when its direction is Output)."""

    @property
    def is_on(self) -> bool | None:
        v = self.hub.get(self._prop)
        return None if v is None else v.lower() == "high"

    async def async_turn_on(self, **kwargs) -> None:
        await self.hub.async_set(self._prop, "High")

    async def async_turn_off(self, **kwargs) -> None:
        await self.hub.async_set(self._prop, "Low")
