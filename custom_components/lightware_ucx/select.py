"""Selects: crosspoint routing and enum settings."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import AUDIO, DISCONNECTED, DISCONNECTED_LABEL, MGMT, USB, VIDEO
from .entity import UCXEntity, add_entities
from .hub import UCXHub


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    hub: UCXHub = entry.runtime_data
    ents: list[SelectEntity] = []

    # Routing -------------------------------------------------------------
    for o in hub.video_outputs:
        ents.append(RouteSelect(hub, f"video_{o}_source", f"{hub.port_name('video', o)} source",
                                f"{VIDEO}/XP/{o}.ConnectedSource", "video", hub.video_inputs,
                                f"{VIDEO}/XP:switch", "{src}:" + o, icon="mdi:video-input-hdmi"))
    if hub.usb_hosts:
        ents.append(RouteSelect(hub, "usb_H1_source", "USB hub host", f"{USB}/XP/H1.ConnectedSource",
                                "usb", hub.usb_hosts, f"{USB}/XP:switch", "{src}:H1", icon="mdi:usb"))
    if (a := hub.audio_out) and f"{AUDIO}/XP/{a}.ConnectedSource" in hub.state:
        ents.append(RouteSelect(hub, f"audio_{a}_source", "Analog audio source",
                                f"{AUDIO}/XP/{a}.ConnectedSource", "audio", hub.audio_inputs,
                                f"{AUDIO}/XP:switch", "{src}:" + a, icon="mdi:speaker"))

    # Autoselect ----------------------------------------------------------
    for o in hub.video_outputs:
        ents.append(EnumSelect(hub, f"video_{o}_autoselect", f"{hub.port_name('video', o)} autoselect",
                               f"{VIDEO}/AUTOSELECT/{o}.Policy", EntityCategory.CONFIG, icon="mdi:auto-mode"))
    ents.append(EnumSelect(hub, "usb_autoselect", "USB autoselect", f"{USB}/AUTOSELECT/H1.Policy",
                           EntityCategory.CONFIG, icon="mdi:auto-mode"))
    ents.append(FixedSelect(hub, "usb_follow", "USB follows video output", f"{USB}/AUTOSELECT/H1.VideoFollowPort",
                            {o: hub.port_name("video", o) for o in hub.video_outputs}, EntityCategory.CONFIG))
    ents.append(EnumSelect(hub, "audio_autoselect", "Audio autoselect", f"{AUDIO}/AUTOSELECT/{hub.audio_out}.Policy",
                           EntityCategory.CONFIG, icon="mdi:auto-mode"))
    ents.append(FixedSelect(hub, "audio_follow", "Audio follows video output", f"{AUDIO}/AUTOSELECT/{hub.audio_out}.VideoFollowPort",
                            {o: hub.port_name("video", o) for o in hub.video_outputs}, EntityCategory.CONFIG))

    # Port settings -------------------------------------------------------
    for o in hub.video_outputs:
        n = hub.port_name("video", o)
        ents += [
            EnumSelect(hub, f"video_{o}_5v", f"{n} 5V", f"{VIDEO}/{o}.Output5VMode", EntityCategory.CONFIG, False),
            EnumSelect(hub, f"video_{o}_signal_type", f"{n} signal type", f"{VIDEO}/{o}.OutputSignalType",
                       EntityCategory.CONFIG, False),
            EnumSelect(hub, f"video_{o}_hdcp_mode", f"{n} HDCP mode", f"{VIDEO}/{o}/HDCP.HdcpMode",
                       EntityCategory.CONFIG, False),
        ]
    for i in hub.video_inputs:
        n = hub.port_name("video", i)
        ents += [
            EnumSelect(hub, f"video_{i}_hdcp", f"{n} allowed HDCP", f"{VIDEO}/{i}/HDCP.AllowedHdcpVersion",
                       EntityCategory.CONFIG, False),
            EnumSelect(hub, f"video_{i}_hpd", f"{n} hotplug", f"{VIDEO}/{i}.HpdMode", EntityCategory.CONFIG, False),
        ]
    for u in hub.usbc_ports:
        n = hub.port_name("usb", u)
        ents += [
            EnumSelect(hub, f"usb_{u}_dp_policy", f"{n} DP alt mode", f"{USB}/{u}.DpAltModePolicy",
                       EntityCategory.CONFIG, False),
            EnumSelect(hub, f"usb_{u}_power_role", f"{n} power role", f"{USB}/{u}.PortPowerRoleSetting",
                       EntityCategory.CONFIG, False),
            EnumSelect(hub, f"usb_{u}_power_reserved", f"{n} reserved power", f"{USB}/{u}/POWER.Reserved",
                       EntityCategory.CONFIG, False, icon="mdi:flash"),
        ]
    for d in hub.usb_devices:
        name = hub.state.get(f"{USB}/H1/{d}.Name", d)
        ents.append(EnumSelect(hub, f"usb_{d}_5v", f"{name} 5V", f"{USB}/H1/{d}.Power5VMode",
                               EntityCategory.CONFIG, False))
    ents.append(EnumSelect(hub, "control_lock", "Front panel lock", f"{MGMT}/UI.ControlLock",
                           EntityCategory.CONFIG, icon="mdi:lock"))
    if hub.has_ocs and hub.ocs_connected:
        ents.append(EnumSelect(hub, "ocs_sensor_type", "Occupancy sensor type", "/V1/MEDIA/OCS/P1.SensorType",
                               EntityCategory.CONFIG, icon="mdi:motion-sensor"))
    for g in hub.gpio_ports:
        name = hub.state.get(f"/V1/MEDIA/GPIO/{g}.Name", g)
        ents.append(EnumSelect(hub, f"gpio_{g}_direction", f"{name} direction", f"/V1/MEDIA/GPIO/{g}.Direction",
                               EntityCategory.CONFIG, icon="mdi:swap-horizontal"))
    if hub.has_dante_in:
        ents.append(EnumSelect(hub, "dante_in_device_type", "Dante input device type",
                               f"{AUDIO}/DANTE_IN.AudioDeviceType", EntityCategory.CONFIG, icon="mdi:microphone"))

    add_entities(hass, entry, "select", (e for e in ents if e.usable), async_add_entities)


class _Base(UCXEntity, SelectEntity):
    def __init__(self, hub, key, name, prop, category=None, enabled=True, icon=None):
        super().__init__(hub, key, name, [prop])
        self._prop = prop
        self._attr_entity_category = category
        self._attr_entity_registry_enabled_default = enabled
        if icon:
            self._attr_icon = icon

    @property
    def usable(self) -> bool:
        return self._prop in self.hub.state and bool(self.options)


class RouteSelect(_Base):
    """Which source feeds a destination; options use the port names."""

    def __init__(self, hub, key, name, prop, kind, sources, method, arg_fmt, icon=None):
        super().__init__(hub, key, name, prop, icon=icon)
        self._kind, self._sources, self._method, self._fmt = kind, sources, method, arg_fmt

    def _label(self, port: str) -> str:
        return DISCONNECTED_LABEL if port == DISCONNECTED else self.hub.port_name(self._kind, port)

    @property
    def options(self) -> list[str]:
        return [self._label(p) for p in self._sources] + [DISCONNECTED_LABEL]

    @property
    def current_option(self) -> str | None:
        v = self.hub.get(self._prop)
        return None if v is None else self._label(v)

    @property
    def extra_state_attributes(self):
        return {"port": self.hub.get(self._prop)}

    async def async_select_option(self, option: str) -> None:
        src = next((p for p in self._sources if self._label(p) == option), DISCONNECTED)
        await self.hub.async_call(self._method, self._fmt.format(src=src))


class EnumSelect(_Base):
    """A property whose allowed values came from the device's MAN text."""

    @property
    def options(self) -> list[str]:
        opts = list(self.hub.options.get(self._prop, []))
        cur = self.hub.get(self._prop)
        # Device replies may differ in case from MAN ("Off" vs "off").
        if cur is not None and cur not in opts:
            match = next((o for o in opts if o.lower() == cur.lower()), None)
            if match is None:
                opts.append(cur)
        return opts

    @property
    def current_option(self) -> str | None:
        cur = self.hub.get(self._prop)
        if cur is None:
            return None
        return next((o for o in self.options if o.lower() == cur.lower()), cur)

    async def async_select_option(self, option: str) -> None:
        await self.hub.async_set(self._prop, option)


class FixedSelect(_Base):
    """A property with a known value -> label map."""

    def __init__(self, hub, key, name, prop, mapping: dict[str, str], category=None):
        super().__init__(hub, key, name, prop, category)
        self._map = mapping

    @property
    def options(self) -> list[str]:
        return list(self._map.values())

    @property
    def current_option(self) -> str | None:
        return self._map.get(self.hub.get(self._prop) or "")

    async def async_select_option(self, option: str) -> None:
        value = next(k for k, v in self._map.items() if v == option)
        await self.hub.async_set(self._prop, value)
