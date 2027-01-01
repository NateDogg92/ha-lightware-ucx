"""Device model: one LW3 connection, a property cache and change listeners."""

from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from collections.abc import Callable

from homeassistant.core import HomeAssistant, callback

from .const import AUDIO, DISCONNECTED, MGMT, MODELS, USB, VIDEO, model_base
from .lw3 import LW3Client, LW3Error

_LOGGER = logging.getLogger(__name__)

_MAN_ENUM = re.compile(r'"([^"]+)"')


class UCXHub:
    """Keeps a live mirror of the LW3 properties Home Assistant uses."""

    def __init__(self, hass: HomeAssistant, host: str, port: int) -> None:
        self.hass = hass
        self.name = "Lightware UCX"
        self.show_advanced = False
        self.model: str | None = None      # chosen in the config flow (may include -LCC)
        self.ocs_connected = False
        self.gpio_ports: list[str] = []
        self.has_ocs = False
        self.has_dante_in = False
        self.has_dante_addon = False
        self.client = LW3Client(host, port)
        self.client.on_change = self._on_change
        self.client.on_connection = self._on_connection
        self.client.on_reconnect = self._async_reconnected
        self._reread: asyncio.Task | None = None
        self.state: dict[str, str] = {}
        self.options: dict[str, list[str]] = {}
        self._listeners: dict[str, set[Callable[[], None]]] = defaultdict(set)
        self._avail_listeners: set[Callable[[], None]] = set()
        self.nodes: list[str] = []
        self.video_inputs: list[str] = []
        self.video_outputs: list[str] = []
        self.usb_hosts: list[str] = []
        self.usb_devices: list[str] = []
        self.audio_inputs: list[str] = []
        # The analog audio output: O2 on a 2x1, O3 on a 2x2/4x2, O4 on a 4x3.
        self.audio_out: str | None = None
        self.ethernet_ports: list[str] = []
        self.usbc_ports: list[str] = []
        self.dp_inputs: list[str] = []

    # -- properties ----------------------------------------------------------

    @property
    def available(self) -> bool:
        return self.client.connected

    @property
    def detected_model(self) -> str:
        return self.state.get("/.ProductName", "")

    @property
    def model_info(self) -> dict:
        return MODELS.get(model_base(self.model or self.detected_model), {})

    @property
    def serial(self) -> str:
        return self.state.get("/.SerialNumber", self.client.host)

    def get(self, prop: str) -> str | None:
        return self.state.get(prop)

    def port_name(self, kind: str, port: str) -> str:
        base = {"video": f"{VIDEO}/XP", "usb": f"{USB}/XP", "audio": f"{AUDIO}/XP"}[kind]
        return self.state.get(f"{base}/{port}.Name") or port

    # -- setup -----------------------------------------------------------------

    async def async_start(self) -> None:
        await self.client.connect()
        await self._discover()
        for node in self.nodes:
            await self.client.subscribe(node)
        await self.async_refresh()
        await self._load_enums()

    async def async_stop(self) -> None:
        if self._reread:
            self._reread.cancel()
        await self.client.close()

    async def _async_reconnected(self) -> None:
        """Re-read now, and again once the UCX has finished booting.

        After a reboot the link comes back while the LW3 tree is still
        partial, so anything not yet visible is picked up by the second pass.
        """
        await self.async_refresh()
        if self._reread:
            self._reread.cancel()

        async def later() -> None:
            await asyncio.sleep(90)
            try:
                await self.async_refresh()
            except (LW3Error, ConnectionError, TimeoutError) as exc:
                _LOGGER.debug("UCX %s delayed re-read failed: %s", self.client.host, exc)

        self._reread = asyncio.create_task(later())

    async def _children(self, path: str) -> list[str]:
        resp = await self.client.get(path)
        return [c.rsplit("/", 1)[1] for c in resp.children]

    async def _discover(self) -> None:
        c = self._children
        xp = await c(f"{VIDEO}/XP")
        self.video_inputs = [p for p in xp if p.startswith("I")]
        self.video_outputs = [p for p in xp if p.startswith("O")]
        usb_xp = await c(f"{USB}/XP")
        self.usb_hosts = [p for p in usb_xp if p.startswith("U")]
        self.usb_devices = await c(f"{USB}/H1") if "H1" in usb_xp else []
        audio_xp = await c(f"{AUDIO}/XP")
        self.audio_inputs = [p for p in audio_xp if p.startswith("I")]
        # Audio outputs named like the video outputs are the HDMI embedders; the
        # one left over is the analog (or, on -D models, Dante) output.
        self.audio_out = next((p for p in audio_xp if p.startswith("O") and p not in self.video_outputs), None)
        self.ethernet_ports = await c("/V1/MEDIA/ETHERNET")
        video_nodes = await c(VIDEO)

        nodes = ["/", f"{MGMT}/UID", f"{MGMT}/UID/PACKAGE", f"{MGMT}/LABEL", f"{MGMT}/UI",
                 f"{MGMT}/UI/DARKMODE", f"{MGMT}/HEALTH", f"{MGMT}/HEALTH/MB/TEMPERATURE/CPU",
                 f"{MGMT}/HEALTH/MB/VOLTAGE/DC_IN_24V", f"{MGMT}/POWER", f"{MGMT}/NETWORK",
                 "/V1/EDID"]
        for p in xp:
            nodes.append(f"{VIDEO}/XP/{p}")
            if p in video_nodes:
                nodes += [f"{VIDEO}/{p}", f"{VIDEO}/{p}/HDCP"]
        for o in self.video_outputs:
            nodes.append(f"{VIDEO}/AUTOSELECT/{o}")
        for p in usb_xp:
            nodes += [f"{USB}/XP/{p}", f"{USB}/{p}"]
        nodes.append(f"{USB}/AUTOSELECT/H1")
        nodes += [f"{USB}/H1/{d}" for d in self.usb_devices]
        for p in audio_xp:
            nodes.append(f"{AUDIO}/XP/{p}")
        nodes += [f"{AUDIO}/{p}" for p in await c(AUDIO) if p[0] in "IO"]
        if self.audio_out:
            nodes.append(f"{AUDIO}/AUTOSELECT/{self.audio_out}")
        nodes += [f"/V1/MEDIA/ETHERNET/{p}" for p in self.ethernet_ports]

        # USB-C specifics (power, DP link) only exist on some ports.
        for u in self.usb_hosts:
            if "POWER" in await c(f"{USB}/{u}"):
                nodes.append(f"{USB}/{u}/POWER")
                self.usbc_ports.append(u)
        for i in self.video_inputs:
            if i in video_nodes and "DP" in await c(f"{VIDEO}/{i}"):
                nodes.append(f"{VIDEO}/{i}/DP")
                self.dp_inputs.append(i)
        # Common to every model: OCS input and GPIO pins.
        media = await c("/V1/MEDIA")
        if "OCS" in media and "P1" in await c("/V1/MEDIA/OCS"):
            self.has_ocs = True
            nodes.append("/V1/MEDIA/OCS/P1")
        if "GPIO" in media:
            self.gpio_ports = await c("/V1/MEDIA/GPIO")
            nodes += [f"/V1/MEDIA/GPIO/{g}" for g in self.gpio_ports]
        # Dante: -D models de-embed to Dante; the -BD model also takes Dante in
        # and has the Dante USB sound card add-on. Only present on those models.
        audio_nodes = await c(AUDIO)
        if "DANTE_IN" in audio_nodes:
            self.has_dante_in = True
            nodes.append(f"{AUDIO}/DANTE_IN")
        if "BD_DANTE_ADDON" in await c("/V1/SYS"):
            self.has_dante_addon = True
            nodes.append("/V1/SYS/BD_DANTE_ADDON")

        # Straight after a boot or firmware update the UCX serves a partial
        # tree for a minute or so; refuse it so setup retries rather than
        # creating a device that is missing half its ports.
        if not self.video_inputs or not self.video_outputs or not self.usb_hosts or not self.audio_inputs:
            raise TimeoutError("UCX is still starting up (LW3 tree incomplete)")
        self.nodes = nodes
        _LOGGER.debug("UCX %s: %d nodes", self.client.host, len(nodes))

    async def async_refresh(self) -> None:
        """Re-read every tracked node (startup and after reconnects)."""
        for node in self.nodes:
            resp = await self.client.get("/.*" if node == "/" else f"{node}.*")
            for key, value in resp.properties.items():
                self._set(key, value)
        self._notify_all()

    async def _load_enums(self) -> None:
        """Ask the device (MAN) for the allowed values of enum properties."""
        props = [f"{VIDEO}/AUTOSELECT/{o}.Policy" for o in self.video_outputs]
        props += [f"{VIDEO}/{o}.Output5VMode" for o in self.video_outputs]
        props += [f"{VIDEO}/{o}.OutputSignalType" for o in self.video_outputs]
        props += [f"{VIDEO}/{o}/HDCP.HdcpMode" for o in self.video_outputs]
        props += [f"{VIDEO}/{i}/HDCP.AllowedHdcpVersion" for i in self.video_inputs]
        props += [f"{VIDEO}/{i}.HpdMode" for i in self.video_inputs]
        props += [f"{USB}/AUTOSELECT/H1.Policy", f"{AUDIO}/AUTOSELECT/{self.audio_out}.Policy",
                  f"{MGMT}/UI.ControlLock"]
        props += [f"{USB}/{u}.DpAltModePolicy" for u in self.usbc_ports]
        props += [f"{USB}/{u}.PortPowerRoleSetting" for u in self.usbc_ports]
        props += [f"{USB}/{u}/POWER.Reserved" for u in self.usbc_ports]
        props += [f"{USB}/H1/{d}.Power5VMode" for d in self.usb_devices]
        props += [f"/V1/MEDIA/GPIO/{g}.Direction" for g in self.gpio_ports]
        props += ["/V1/MEDIA/OCS/P1.SensorType", f"{AUDIO}/DANTE_IN.AudioDeviceType"]
        for prop in props:
            if prop not in self.state:
                continue
            try:
                resp = await self.client.request(f"MAN {prop}")
            except (LW3Error, ConnectionError, TimeoutError):
                continue
            for line in resp.lines:
                if line.startswith("pm "):
                    found = _MAN_ENUM.findall(line.split("[", 1)[-1].split("]", 1)[0])
                    if found:
                        self.options[prop] = found

    # -- change handling -------------------------------------------------------

    def _set(self, key: str, value: str) -> bool:
        if self.state.get(key) == value:
            return False
        self.state[key] = value
        return True

    @callback
    def _on_change(self, key: str, value: str) -> None:
        if self._set(key, value):
            for cb in list(self._listeners.get(key, ())):
                cb()

    @callback
    def _on_connection(self, up: bool) -> None:
        self._notify_all()

    def _notify_all(self) -> None:
        for cbs in list(self._listeners.values()):
            for cb in list(cbs):
                cb()
        for cb in list(self._avail_listeners):
            cb()

    @callback
    def listen(self, props: list[str], cb: Callable[[], None]) -> Callable[[], None]:
        for p in props:
            self._listeners[p].add(cb)
        self._avail_listeners.add(cb)

        def remove() -> None:
            for p in props:
                self._listeners[p].discard(cb)
            self._avail_listeners.discard(cb)

        return remove

    # -- commands ----------------------------------------------------------------

    async def async_set(self, prop: str, value: str) -> None:
        new = await self.client.set(prop, value)
        # The SET reply carries the new value; apply it without waiting for CHG.
        if new is not None:
            self._on_change(prop, new)

    async def async_call(self, method: str, args: str = "") -> None:
        await self.client.call(method, args)

    def resolve_video_input(self, ref: str, allow_off: bool = False) -> str:
        """Accept a port id (I1), a 1-based number or a port name.

        With allow_off, "0" / "off" / "none" / "disconnected" mean no source.
        """
        ref = str(ref).strip()
        if allow_off and ref.lower() in ("0", "off", "none", "disconnected"):
            return DISCONNECTED
        if ref.upper() in self.video_inputs:
            return ref.upper()
        if ref.isdigit() and f"I{ref}" in self.video_inputs:
            return f"I{ref}"
        for p in self.video_inputs:
            if self.port_name("video", p).lower() == ref.lower():
                return p
        raise ValueError(f"Unknown video input {ref!r}")

    def resolve_video_output(self, ref: str) -> str:
        ref = str(ref).strip()
        if ref.upper() in self.video_outputs:
            return ref.upper()
        if ref.isdigit() and f"O{ref}" in self.video_outputs:
            return f"O{ref}"
        for p in self.video_outputs:
            if self.port_name("video", p).lower() == ref.lower():
                return p
        raise ValueError(f"Unknown video output {ref!r}")

    async def switch_video(self, inp: str, out: str | None = None) -> None:
        if out is None:
            await self.async_call(f"{VIDEO}/XP:switchAll", inp)
        else:
            await self.async_call(f"{VIDEO}/XP:switch", f"{inp}:{out}")

    async def toggle_video(self, inputs: list[str]) -> str:
        """Send the next input in `inputs` to every output; returns the chosen port.

        "Current" is the input on the first output. If the outputs disagree
        (or show something not in the list) the first input in the list wins.
        """
        current = {self.get(f"{VIDEO}/XP/{o}.ConnectedSource") for o in self.video_outputs}
        if len(current) == 1 and (cur := current.pop()) in inputs:
            nxt = inputs[(inputs.index(cur) + 1) % len(inputs)]
        else:
            nxt = inputs[0]
        await self.switch_video(nxt)
        return nxt

    async def apply_layout(self, layout: dict[str, str]) -> None:
        """Apply {"O1": "I1", "O2": "I3", "H1": "U1"}: one atomic video switch, then USB.

        USB goes second so that an explicit host wins over the hub's
        "Follow video" autoselect, which reacts to the video switch.
        """
        video = {o: i for o, i in layout.items() if o != "H1"}
        if video:
            await self.async_call(f"{VIDEO}/XP:switch", ";".join(f"{i}:{o}" for o, i in video.items()))
        if "H1" in layout:
            await self.async_call(f"{USB}/XP:switch", f"{layout['H1']}:H1")

    async def toggle_layouts(self, layouts: list[dict[str, str]]) -> int:
        """Apply the layout after the one currently showing; returns its index.

        If the outputs match no layout in the list (e.g. changed by hand), the
        first layout is applied.
        """
        def showing(layout: dict[str, str]) -> bool:
            # Match on video only: USB may have been moved by hand since.
            return all(self.get(f"{VIDEO}/XP/{o}.ConnectedSource") == i for o, i in layout.items() if o != "H1")

        cur = next((n for n, lay in enumerate(layouts) if showing(lay)), None)
        nxt = 0 if cur is None else (cur + 1) % len(layouts)
        await self.apply_layout(layouts[nxt])
        return nxt

    def resolve_usb_host(self, ref: str) -> str:
        """USB host for the hub: U1, a number, a port name, or 0/off for none."""
        ref = str(ref).strip()
        if ref.lower() in ("0", "off", "none", "disconnected"):
            return DISCONNECTED
        if ref.upper() in self.usb_hosts:
            return ref.upper()
        if ref.isdigit() and f"U{ref}" in self.usb_hosts:
            return f"U{ref}"
        for p in self.usb_hosts:
            if self.port_name("usb", p).lower() == ref.lower():
                return p
        raise ValueError(f"Unknown USB host {ref!r}")

    def parse_routes(self, routes: str) -> dict[str, str]:
        """Parse "I1:O1;I3:O2;U1:H1" into {"O1": "I1", "O2": "I3", "H1": "U1"}.

        Video outputs take ids, numbers or names; the USB hub is H1 (or
        "usb" / "hub"). 0 or off as the source disconnects.
        """
        layout: dict[str, str] = {}
        for part in filter(None, (p.strip() for p in routes.split(";"))):
            src, sep, dst = part.partition(":")
            if not sep:
                raise ValueError(f"Route {part!r} must look like INPUT:OUTPUT")
            if dst.strip().lower() in ("h1", "usb", "hub", "usb hub"):
                layout["H1"] = self.resolve_usb_host(src)
            else:
                layout[self.resolve_video_output(dst)] = self.resolve_video_input(src, allow_off=True)
        if not layout:
            raise ValueError("No routes given")
        return layout
