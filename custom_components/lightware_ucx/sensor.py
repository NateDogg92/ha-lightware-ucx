"""Sensors: signal details, USB-C state, health readings."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass as SDC, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfElectricCurrent, UnitOfElectricPotential, UnitOfPower, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DISCONNECTED, MGMT, USB, VIDEO
from .entity import UCXEntity, add_entities
from .hub import UCXHub

NA = ("N/A", "")


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    hub: UCXHub = entry.runtime_data
    ents: list[SensorEntity] = []
    for p in hub.video_inputs + hub.video_outputs:
        n = hub.port_name("video", p)
        ents.append(SignalSensor(hub, p, n))
        ents.append(TextSensor(hub, f"video_{p}_hdcp", f"{n} HDCP", f"{VIDEO}/{p}/HDCP.ActiveHdcpVersion",
                               EntityCategory.DIAGNOSTIC, enabled=False, icon="mdi:shield-key"))
    for i in hub.video_inputs:
        ents.append(DestinationsSensor(hub, i))
    for i in hub.dp_inputs:
        ents.append(TextSensor(hub, f"video_{i}_dp_link", f"{hub.port_name('video', i)} DP link",
                               f"{VIDEO}/{i}/DP.LinkStatus", EntityCategory.DIAGNOSTIC,
                               extra=[f"{VIDEO}/{i}/DP.LaneCount"]))
    for u in hub.usbc_ports:
        n = hub.port_name("usb", u)
        ents += [
            TextSensor(hub, f"usb_{u}_alt_mode", f"{n} alt mode", f"{USB}/{u}.ActiveAltMode", icon="mdi:usb-c-port",
                       extra=[f"{USB}/{u}.ActiveDpAltModePins", f"{USB}/{u}.ActivePortDataRole",
                              f"{USB}/{u}.ActivePortPowerRole"]),
            TextSensor(hub, f"usb_{u}_charging", f"{n} charging", f"{USB}/{u}.ChargingState", icon="mdi:battery-charging"),
            NumSensor(hub, f"usb_{u}_vbus", f"{n} VBUS voltage", f"{USB}/{u}.VbusVoltage",
                      UnitOfElectricPotential.VOLT, SDC.VOLTAGE, EntityCategory.DIAGNOSTIC, enabled=False),
            NumSensor(hub, f"usb_{u}_max_current", f"{n} max current", f"{USB}/{u}.MaxVbusCurrent",
                      UnitOfElectricCurrent.AMPERE, SDC.CURRENT, EntityCategory.DIAGNOSTIC, enabled=False),
            NumSensor(hub, f"usb_{u}_power_allocated", f"{n} power allocated", f"{USB}/{u}/POWER.Allocated",
                      UnitOfPower.WATT, SDC.POWER, EntityCategory.DIAGNOSTIC, enabled=False),
            ChargePower(hub, u, n),
        ]
    ents += [
        NumSensor(hub, "cpu_temp", "CPU temperature", f"{MGMT}/HEALTH/MB/TEMPERATURE/CPU.Value",
                  UnitOfTemperature.CELSIUS, SDC.TEMPERATURE, EntityCategory.DIAGNOSTIC),
        NumSensor(hub, "dc_in", "DC input voltage", f"{MGMT}/HEALTH/MB/VOLTAGE/DC_IN_24V.Value",
                  UnitOfElectricPotential.VOLT, SDC.VOLTAGE, EntityCategory.DIAGNOSTIC),
        NumSensor(hub, "power_allocated", "USB-C power allocated", f"{MGMT}/POWER.Allocated",
                  UnitOfPower.WATT, SDC.POWER, EntityCategory.DIAGNOSTIC, enabled=False),
        TextSensor(hub, "edid", "Emulated EDIDs", "/V1/EDID.EdidStatus", EntityCategory.DIAGNOSTIC, enabled=False),
        TextSensor(hub, "ip_address", "IP address", f"{MGMT}/NETWORK.IpAddress", EntityCategory.DIAGNOSTIC,
                   enabled=False, icon="mdi:ip-network"),
        TextSensor(hub, "firmware", "Firmware", f"{MGMT}/UID/PACKAGE.Version", EntityCategory.DIAGNOSTIC,
                   icon="mdi:chip"),
    ]
    add_entities(hass, entry, "sensor", (e for e in ents if e._props[0] in hub.state), async_add_entities)


class TextSensor(UCXEntity, SensorEntity):
    def __init__(self, hub, key, name, prop, category=None, enabled=True, icon=None, extra=None):
        super().__init__(hub, key, name, [prop] + (extra or []))
        self._prop = prop
        self._attr_entity_category = category
        self._attr_entity_registry_enabled_default = enabled
        if icon:
            self._attr_icon = icon

    @property
    def native_value(self):
        v = self.hub.get(self._prop)
        return None if v in NA or v is None else v

    @property
    def extra_state_attributes(self):
        return {p.rsplit(".", 1)[1]: self.hub.get(p) for p in self._props[1:]} or None


class NumSensor(UCXEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, hub, key, name, prop, unit, device_class, category=None, enabled=True):
        super().__init__(hub, key, name, [prop])
        self._prop = prop
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_entity_category = category
        self._attr_entity_registry_enabled_default = enabled

    @property
    def native_value(self):
        try:
            return float(self.hub.get(self._prop))
        except (TypeError, ValueError):
            return None


class ChargePower(UCXEntity, SensorEntity):
    """Power the UCX is delivering to a laptop: live VBUS x the negotiated current, 0 when not charging."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_device_class = SDC.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:battery-charging"

    def __init__(self, hub, port, name):
        base = f"{USB}/{port}"
        super().__init__(hub, f"usb_{port}_charge_power", f"{name} charging power",
                         [f"{base}.ChargingState", f"{base}.VbusVoltage", f"{base}.MaxVbusCurrent"])

    @property
    def extra_state_attributes(self):
        limit = self.hub.model_info.get("usbc_w")
        return {"max_per_port": limit} if limit else None

    @property
    def native_value(self):
        state, volts, amps = (self.hub.get(p) for p in self._props)
        if state != "Charging":
            return 0
        try:
            return round(float(volts) * float(amps), 1)
        except (TypeError, ValueError):
            return None


class SignalSensor(TextSensor):
    """Active resolution, with the rest of the signal details as attributes."""

    DETAILS = ("SignalType", "RefreshRate", "TotalResolution", "Scan", "ColorSpace", "ColorDepth", "ColorRange")

    def __init__(self, hub, port, name):
        base = f"{VIDEO}/{port}"
        super().__init__(hub, f"video_{port}_resolution", f"{name} resolution", f"{base}.ActiveResolution",
                         icon="mdi:monitor-screenshot", extra=[f"{base}.{d}" for d in self.DETAILS])

    @property
    def native_value(self):
        v = self.hub.get(self._prop)
        if v in NA or v is None:
            return "No signal"
        rate = self.hub.get(self._props[2])
        try:
            return f"{v}@{float(rate):g}"
        except (TypeError, ValueError):
            return v


class DestinationsSensor(TextSensor):
    """Which outputs an input currently feeds."""

    def __init__(self, hub, port):
        super().__init__(hub, f"video_{port}_destinations", f"{hub.port_name('video', port)} routed to",
                         f"{VIDEO}/XP/{port}.ConnectedDestinations", EntityCategory.DIAGNOSTIC,
                         icon="mdi:arrow-decision")

    @property
    def native_value(self):
        v = self.hub.get(self._prop)
        if not v:
            return "None"
        return ", ".join(self.hub.port_name("video", o) for o in v.split(";") if o and o != DISCONNECTED) or "None"
