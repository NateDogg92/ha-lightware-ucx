"""Binary sensors: link/signal presence, health, connectivity."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass as BDC, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import MGMT, USB, VIDEO
from .entity import UCXEntity, add_entities
from .hub import UCXHub


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    hub: UCXHub = entry.runtime_data
    ents: list[BinarySensorEntity] = [LinkSensor(hub)]
    for p in hub.video_inputs + hub.video_outputs:
        n = hub.port_name("video", p)
        ents += [
            PropBinary(hub, f"video_{p}_connected", f"{n} connected", f"{VIDEO}/XP/{p}.Connected", BDC.PLUG),
            PropBinary(hub, f"video_{p}_signal", f"{n} signal", f"{VIDEO}/XP/{p}.SignalPresent", BDC.CONNECTIVITY),
            PropBinary(hub, f"video_{p}_embedded_audio", f"{n} embedded audio", f"{VIDEO}/XP/{p}.EmbeddedAudioPresent",
                       enabled=False, icon="mdi:music-note"),
        ]
    for u in hub.usb_hosts:
        ents.append(PropBinary(hub, f"usb_{u}_connected", f"{hub.port_name('usb', u)} connected",
                               f"{USB}/{u}.Connected", BDC.PLUG))
    for u in hub.usbc_ports:
        ents.append(PropBinary(hub, f"usb_{u}_dp_alt", f"{hub.port_name('usb', u)} host supports DP alt mode",
                               f"{USB}/{u}.HostSupportsDpAltMode", category=EntityCategory.DIAGNOSTIC, enabled=False))
    for e in hub.ethernet_ports:
        name = hub.state.get(f"/V1/MEDIA/ETHERNET/{e}.Name", e)
        ents.append(PropBinary(hub, f"eth_{e}_link", f"{name} link", f"/V1/MEDIA/ETHERNET/{e}.LinkUp",
                               BDC.CONNECTIVITY, EntityCategory.DIAGNOSTIC, enabled=e != "P1"))
    ents.append(PropBinary(hub, "dark_mode_active", "Dark mode active", f"{MGMT}/UI/DARKMODE.Status",
                           category=EntityCategory.DIAGNOSTIC, icon="mdi:brightness-4"))
    ents.append(HealthProblem(hub, "health_problem", "Health", f"{MGMT}/HEALTH.OverallHealthState"))
    # Occupancy sensor on the OCS input - only when one is actually wired up
    # (an unconnected input floats "Occupied").
    if hub.has_ocs and hub.ocs_connected:
        ents.append(ValueBinary(hub, "ocs_occupancy", "Occupancy", "/V1/MEDIA/OCS/P1.State", "Occupied", BDC.OCCUPANCY))
    for g in hub.gpio_ports:
        name = hub.state.get(f"/V1/MEDIA/GPIO/{g}.Name", g)
        ents.append(ValueBinary(hub, f"gpio_{g}_input", f"{name} input", f"/V1/MEDIA/GPIO/{g}.Input", "High",
                                category=EntityCategory.DIAGNOSTIC))
    add_entities(hass, entry, "binary_sensor", (e for e in ents if not e._props or e._props[0] in hub.state), async_add_entities)


class PropBinary(UCXEntity, BinarySensorEntity):
    def __init__(self, hub, key, name, prop, device_class=None, category=None, enabled=True, icon=None):
        super().__init__(hub, key, name, [prop])
        self._prop = prop
        self._attr_device_class = device_class
        self._attr_entity_category = category
        self._attr_entity_registry_enabled_default = enabled
        if icon:
            self._attr_icon = icon

    @property
    def is_on(self) -> bool | None:
        v = self.hub.get(self._prop)
        return None if v is None else v.lower() == "true"


class ValueBinary(PropBinary):
    """On when the property equals a given value (e.g. State == "Occupied")."""

    def __init__(self, hub, key, name, prop, on_value, device_class=None, category=None):
        super().__init__(hub, key, name, prop, device_class, category)
        self._on_value = on_value

    @property
    def is_on(self) -> bool | None:
        v = self.hub.get(self._prop)
        return None if v is None else v.lower() == self._on_value.lower()


class HealthProblem(PropBinary):
    def __init__(self, hub, key, name, prop):
        super().__init__(hub, key, name, prop, BDC.PROBLEM, EntityCategory.DIAGNOSTIC)
        self._props += [f"{MGMT}/HEALTH.VoltageState", f"{MGMT}/HEALTH.TemperatureState"]

    @property
    def is_on(self) -> bool | None:
        v = self.hub.get(self._prop)
        return None if v is None else v.upper() != "OK"

    @property
    def extra_state_attributes(self):
        return {"overall": self.hub.get(self._prop),
                "voltage": self.hub.get(f"{MGMT}/HEALTH.VoltageState"),
                "temperature": self.hub.get(f"{MGMT}/HEALTH.TemperatureState")}


class LinkSensor(UCXEntity, BinarySensorEntity):
    """Whether Home Assistant currently holds the LW3 control connection."""

    _attr_device_class = BDC.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub):
        super().__init__(hub, "lw3_connection", "Control connection", [])

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.hub.available
