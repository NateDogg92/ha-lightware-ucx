"""A Lightware UCX simulator speaking LW3 over TCP, for tests.

The property tree is a real UCX-4x2-HC30 recording (fixtures/ucx-4x2-hc30.json:
every node, value, read/write flag and the device's own MAN text). Other
models are derived from it with the port tables in the UCX user manual
(section 12.2 "Port Numbering"): ports are dropped, renumbered or cloned and
the Dante nodes added, so each model exposes the paths a real one would.

What is simulated:
  GET node / node.* / node.Prop, SET (rejecting read-only properties and
  values outside the MAN enum), CALL (crosspoint switch / switchAll for
  video, audio and USB; everything else acknowledges), MAN, OPEN/CLOSE with
  CHG notifications (a node, or "node/*" for its direct children), request
  signatures, and LW3 escaping.
  Crosspoint state (ConnectedSource / ConnectedDestinations) is kept
  consistent, and the USB hub follows video output 1 when its autoselect
  policy is "Follow video", as on the real unit.

Test hooks: `booting` (serve the partial tree a UCX shows while starting),
`drop_connections()`, `set_prop()` (a front-panel style change that notifies
subscribers) and `log` (every command received).
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "ucx-4x2-hc30.json"
VIDEO, AUDIO, USB = "/V1/MEDIA/VIDEO", "/V1/MEDIA/AUDIO", "/V1/MEDIA/USB"

# Per model: (new id, id in the 4x2-HC30 recording to copy, port name).
_IN_4X2 = [("I1", "I1", "USB-C in 1"), ("I2", "I2", "USB-C in 2"), ("I3", "I3", "HDMI in 3"), ("I4", "I4", "HDMI in 4")]
_USB_4X2 = [("U1", "U1", "USB-C Host 1"), ("U2", "U2", "USB-C Host 2"), ("U3", "U3", "USB-B Host 3"), ("U4", "U4", "USB-B Host 4")]
_USB_HC40 = _USB_4X2[:3] + [("U4", "U4", "USB-B/USB-C Host 4")]
LAYOUTS = {
    "2x1": {"vin": [("I1", "I1", "USB-C in 1"), ("I2", "I3", "HDMI in 3")], "vout": [("O1", "O1", "HDMI out 1")],
            "analog": "O2", "usb": [("U1", "U1", "USB-C Host 1"), ("U2", "U3", "USB-B Host 3")],
            "eth": ["P1", "P2", "P3", "P4"], "serial": ["P1"]},
    "2x2": {"vin": [("I1", "I3", "HDMI in 3"), ("I2", "I4", "HDMI in 4")],
            "vout": [("O1", "O1", "HDMI out 1"), ("O2", "O2", "HDMI out 2")],
            "analog": "O3", "usb": [("U1", "U3", "USB-B Host 3"), ("U2", "U4", "USB-B Host 4")],
            "eth": ["P1"], "serial": ["P1", "P2"]},
    "4x2": {"vin": _IN_4X2, "vout": [("O1", "O1", "HDMI out 1"), ("O2", "O2", "HDMI out 2")],
            "analog": "O3", "usb": _USB_4X2, "eth": ["P1", "P2", "P3", "P4", "P5"], "serial": ["P1", "P2"]},
    "4x3": {"vin": _IN_4X2, "vout": [("O1", "O1", "HDMI out 1"), ("O2", "O2", "HDMI out 2"), ("O3", "O2", "HDMI out 3")],
            "analog": "O4", "usb": _USB_HC40, "eth": ["P1", "P2", "P3", "P4", "P5"], "serial": ["P1", "P2"]},
}
MODEL_SPECS = {
    "UCX-2x1-HC30": ("2x1", 60, None), "UCX-2x1-HC40": ("2x1", 100, None),
    "UCX-2x2-H30": ("2x2", 0, None), "UCX-2x2-H40": ("2x2", 0, None),
    "UCX-4x2-HC30": ("4x2", 60, None), "UCX-4x2-HC40": ("4x2", 100, None),
    "UCX-4x2-HC30D": ("4x2", 60, "output"), "UCX-4x2-HC40D": ("4x2", 100, "output"),
    "UCX-4x3-HC40": ("4x3", 100, None), "UCX-4x3-HC40-BD": ("4x3", 100, "bidirectional"),
}
PORT = re.compile(r"^[IOUPD]\d$")


def _esc(v: str) -> str:
    return "".join("\\" + c if c in "\\{}#%()" else c for c in v)


def _unesc(v: str) -> str:
    out, it = [], iter(v)
    for ch in it:
        out.append(next(it, "") if ch == "\\" else ch)
    return "".join(out)


def _enum(man: str) -> list[str]:
    head = man.split("]", 1)[0] if man.startswith("[") else ""
    return re.findall(r'"([^"]+)"', head)


def build_tree(model: str) -> dict[str, dict]:
    """Nodes for `model`: {path: {"props": {name: {value, rw, man}}, "methods": {...}, "children": [...]}}."""
    rec = json.loads(FIXTURE.read_text())["nodes"]
    layout_name, usbc_w, dante = MODEL_SPECS[model]
    L = LAYOUTS[layout_name]
    vin = L["vin"] + [("I5", "I5", "Welcome Screen")]
    # namespace -> {recorded id: [(new id, name), ...]}
    maps: dict[str, dict[str, list[tuple[str, str]]]] = {VIDEO: {}, AUDIO: {}, USB: {}}
    for new, src, name in vin + L["vout"]:
        maps[VIDEO].setdefault(src, []).append((new, name))
    for new, src, name in L["vin"]:
        maps[AUDIO].setdefault(src, []).append((new, name))
    for new, src, name in L["vout"]:
        maps[AUDIO].setdefault(src, []).append((new, name))
    maps[AUDIO]["O3"] = [(L["analog"], "Audio out")]
    for new, src, name in L["usb"]:
        maps[USB].setdefault(src, []).append((new, name))
    for keep in ("H1", "D1", "D2", "D3", "D4"):
        maps[USB][keep] = [(keep, None)]
    keep_simple = {"/V1/MEDIA/ETHERNET": L["eth"], "/V1/MEDIA/SERIAL": L["serial"]}

    tree: dict[str, dict] = {}
    for path, node in rec.items():
        ns = next((n for n in (VIDEO, AUDIO, USB) if path == n or path.startswith(n + "/")), None)
        segs = path.split("/")
        variants = [(segs, None)]
        if ns:
            base = len(ns.split("/"))
            for i in range(base, len(segs)):
                if PORT.match(segs[i]):
                    new_variants = []
                    for vs, nm in variants:
                        for new, name in maps[ns].get(segs[i], []):
                            v2 = list(vs)
                            v2[i] = new
                            new_variants.append((v2, name if i == len(segs) - 1 else nm))
                    variants = new_variants
        else:
            for pre, allowed in keep_simple.items():
                if path.startswith(pre + "/") and segs[len(pre.split("/"))] not in allowed:
                    variants = []
        for vs, name in variants:
            n = copy.deepcopy(node)
            n["children"] = []
            if name and "Name" in n["props"]:
                n["props"]["Name"]["value"] = name
            tree["/".join(vs) or "/"] = n

    # SWITCHABLE nodes list one property per input.
    video_ins = [v[0] for v in vin]
    audio_ins = [v[0] for v in L["vin"]]
    for path, n in tree.items():
        if path.endswith("/SWITCHABLE"):
            ins = video_ins if path.startswith(VIDEO) else (audio_ins if path.startswith(AUDIO) else [u[0] for u in L["usb"]])
            tpl = next(iter(n["props"].values()))
            n["props"] = {k: dict(tpl, value="OK") for k in ["0", *ins]}

    # Model identity and capabilities.
    root = tree["/"]["props"]
    root["ProductName"]["value"] = model
    tree["/V1/MANAGEMENT/UID"]["props"]["ProductName"]["value"] = model
    tree["/V1/EDID"]["props"]["EdidStatus"]["value"] = ";".join(f"F147:E{i + 1}" for i in range(len(L["vin"])))
    if usbc_w == 100:
        for path, n in tree.items():
            if path.startswith(USB + "/U") and path.endswith("/POWER") and "Reserved" in n["props"]:
                n["props"]["Reserved"]["man"] = '["15 W" | "30 W" | "60 W" | "100 W"] guaranteed minimum power'
    if dante == "bidirectional":
        tree[f"{AUDIO}/DANTE_IN"] = {"children": [], "methods": {}, "props": {
            "AudioDeviceType": {"value": "Speakerphone", "rw": True,
                                "man": '["Speakerphone" | "Echo-canceling speakerphone" | "Echo-suppressing speakerphone"] type of the Dante audio input device'},
            "DeviceDescriptor": {"value": "Dante input", "rw": True, "man": "[<text>] Dante input device name"},
        }}
        tree["/V1/SYS/BD_DANTE_ADDON"] = {"children": [], "methods": {}, "props": {
            "Enabled": {"value": "false", "rw": True, "man": '["true" | "false"] Dante USB sound card'}}}

    # Rebuild child lists from the paths that now exist.
    for path in sorted(tree, key=_natural):
        if path == "/":
            continue
        parent = path.rsplit("/", 1)[0] or "/"
        if parent in tree:
            tree[parent]["children"].append(path)
    return tree


def _natural(p: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p)]


class UCXSim:
    def __init__(self, model: str = "UCX-4x2-HC30") -> None:
        self.model = model
        self.tree = build_tree(model)
        self.booting = False
        self.log: list[str] = []
        self._server: asyncio.AbstractServer | None = None
        self._conns: dict[asyncio.StreamWriter, set[str]] = {}
        self.host, self.port = "127.0.0.1", 0
        # Start from a known routing: output n shows input n (or the last one).
        vins = self.video_inputs
        for k, o in enumerate(self.video_outputs):
            self._route(VIDEO, {o: vins[min(k, len(vins) - 1)]}, notify=False)
        hosts = self.usb_hosts
        if hosts:
            self._route(USB, {"H1": hosts[0]}, notify=False)

    # -- topology ------------------------------------------------------------------
    def _xp(self, ns: str, prefix: str) -> list[str]:
        return [c.rsplit("/", 1)[1] for c in self.tree.get(f"{ns}/XP", {}).get("children", [])
                if c.rsplit("/", 1)[1].startswith(prefix)]

    @property
    def video_inputs(self) -> list[str]:
        return self._xp(VIDEO, "I")

    @property
    def video_outputs(self) -> list[str]:
        return self._xp(VIDEO, "O")

    @property
    def usb_hosts(self) -> list[str]:
        return self._xp(USB, "U")

    def get(self, path: str, prop: str) -> str | None:
        p = self.tree.get(path, {}).get("props", {}).get(prop)
        return p["value"] if p else None

    # -- server -------------------------------------------------------------------
    async def start(self) -> int:
        self._server = await asyncio.start_server(self._handle, self.host, 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        self.drop_connections()
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    def drop_connections(self) -> None:
        for w in list(self._conns):
            w.close()
        self._conns.clear()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._conns[writer] = set()
        try:
            while line := await reader.readline():
                text = line.decode().rstrip("\r\n")
                if not text:
                    continue
                sig, hashmark, cmd = text.partition("#")
                if not hashmark:
                    sig, cmd = None, text
                self.log.append(cmd)
                out = self._command(cmd, writer)
                lines = ([f"{{{sig}"] + out + ["}"]) if sig else out
                writer.write("".join(f"{l}\r\n" for l in lines).encode())
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self._conns.pop(writer, None)
            writer.close()

    # -- protocol -----------------------------------------------------------------
    def _visible(self, path: str) -> bool:
        if not self.booting:
            return path in self.tree
        # While booting a UCX serves only the outputs of the video tree.
        return path in ("/", "/V1", "/V1/MEDIA", VIDEO) or path.startswith(f"{VIDEO}/O") and "/" not in path[len(VIDEO) + 2:]

    def _command(self, cmd: str, writer) -> list[str]:
        verb, _, arg = cmd.partition(" ")
        if verb == "GET":
            return self._get(arg)
        if verb == "SET":
            return self._set(arg)
        if verb == "CALL":
            return self._call(arg)
        if verb == "MAN":
            return self._man(arg)
        if verb == "OPEN":
            self._conns.setdefault(writer, set()).add(arg)
            return [f"o- {arg}"]
        if verb == "CLOSE":
            self._conns.setdefault(writer, set()).discard(arg)
            return [f"c- {arg}"]
        return [f"nE {cmd} %E001:Syntax error"]

    def _get(self, arg: str) -> list[str]:
        if "." in arg.rsplit("/", 1)[-1]:
            path, prop = arg.rsplit(".", 1)
            path = path or "/"
            if not self._visible(path):
                return [f"pE {arg} %E002: Not exists"]
            node = self.tree[path]
            if prop == "*":
                key = "/" if path == "/" else path
                out = [f"{'pw' if p['rw'] else 'pr'} {key}.{n}={_esc(p['value'])}" for n, p in node["props"].items()]
                return out + [f"m- {path}:{m}" for m in node["methods"]]
            p = node["props"].get(prop)
            if not p:
                return [f"pE {arg} %E002: Not exists"]
            return [f"{'pw' if p['rw'] else 'pr'} {arg}={_esc(p['value'])}"]
        if not self._visible(arg):
            return [f"nE {arg} %E002: Not exists"]
        return [f"n- {c}" for c in self.tree[arg]["children"] if self._visible(c)]

    def _set(self, arg: str) -> list[str]:
        target, _, raw = arg.partition("=")
        path, _, prop = target.rpartition(".")
        node = self.tree.get(path or "/")
        p = node and node["props"].get(prop)
        if not p or not self._visible(path or "/"):
            return [f"pE {target} %E002: Not exists"]
        if not p["rw"]:
            return [f"pE {target} %E005:Read-only"]
        value = _unesc(raw)
        opts = _enum(p.get("man", ""))
        if opts and value.lower() not in (o.lower() for o in opts):
            return [f"pE {target} %E004:Invalid value"]
        if opts:
            value = next(o for o in opts if o.lower() == value.lower())
        self._change(path or "/", prop, value)
        return [f"pw {target}={_esc(value)}"]

    def _call(self, arg: str) -> list[str]:
        m = re.match(r"^(.*):(\w+)\((.*)\)$", arg)
        if not m:
            return [f"mE {arg} %E001:Syntax error"]
        path, method, args = m.group(1), m.group(2), m.group(3)
        if not self._visible(path) or method not in self.tree[path]["methods"]:
            return [f"mE {path}:{method} %E002: Not exists"]
        ns = next((n for n in (VIDEO, AUDIO, USB) if path == f"{n}/XP"), None)
        if ns and method in ("switch", "switchAll"):
            ins, outs = (self.video_inputs, self.video_outputs) if ns == VIDEO else \
                        ((self._xp(AUDIO, "I"), self._xp(AUDIO, "O")) if ns == AUDIO else (self.usb_hosts, ["H1"]))
            if method == "switchAll":
                pairs = {o: args for o in outs}
            else:
                pairs = {}
                for part in filter(None, args.split(";")):
                    src, _, dst = part.partition(":")
                    pairs[dst] = src
            if any(d not in outs or (s != "0" and s not in ins) for d, s in pairs.items()):
                return [f"mF {path}:{method} %E002: Not exists"]
            self._route(ns, pairs)
        return [f"mO {path}:{method}="]

    def _man(self, arg: str) -> list[str]:
        if ":" in arg.rsplit("/", 1)[-1]:
            path, method = arg.rsplit(":", 1)
            man = self.tree.get(path, {}).get("methods", {}).get(method)
            return [f"mm {arg} {man}"] if man is not None else [f"mE {arg} %E002: Not exists"]
        path, prop = arg.rsplit(".", 1)
        p = self.tree.get(path or "/", {}).get("props", {}).get(prop)
        return [f"pm {arg} {p.get('man', '')}"] if p else [f"pE {arg} %E002: Not exists"]

    # -- state changes ------------------------------------------------------------
    def set_prop(self, path: str, prop: str, value: str) -> None:
        """A change made on the device itself (front panel, another controller)."""
        self._change(path, prop, value)

    def _change(self, path: str, prop: str, value: str) -> None:
        p = self.tree[path]["props"][prop]
        if p["value"] == value:
            return
        p["value"] = value
        parent = path.rsplit("/", 1)[0] or "/"
        line = f"CHG {'' if path == '/' else path}.{prop}={_esc(value)}\r\n".encode()
        for w, subs in list(self._conns.items()):
            if path in subs or f"{parent}/*" in subs:
                try:
                    w.write(line)
                except (ConnectionError, RuntimeError):
                    pass

    def _route(self, ns: str, pairs: dict[str, str], notify: bool = True) -> None:
        setp = self._change if notify else (lambda pth, pr, v: self.tree[pth]["props"][pr].__setitem__("value", v))
        for dst, src in pairs.items():
            setp(f"{ns}/XP/{dst}", "ConnectedSource", src)
        # ConnectedDestinations on every source.
        srcs = [c.rsplit("/", 1)[1] for c in self.tree[f"{ns}/XP"]["children"]]
        dsts = [s for s in srcs if s.startswith("O") or s == "H1"]
        for s in srcs:
            if s in dsts or "ConnectedDestinations" not in self.tree[f"{ns}/XP/{s}"]["props"]:
                continue
            fed = [d for d in dsts if self.get(f"{ns}/XP/{d}", "ConnectedSource") == s]
            setp(f"{ns}/XP/{s}", "ConnectedDestinations", ";".join(fed))
        # The USB hub follows video output 1 when its policy says so.
        if ns == VIDEO and notify and self.get(f"{USB}/AUTOSELECT/H1", "Policy") == "Follow video":
            follow = self.get(f"{USB}/AUTOSELECT/H1", "VideoFollowPort")
            if follow in pairs:
                host = self._usb_for(pairs[follow])
                if host:
                    self._route(USB, {"H1": host})

    def _usb_for(self, video_in: str) -> str | None:
        """The USB host that belongs to a video input, by port name (USB-C in 1 -> USB-C Host 1...)."""
        name = self.get(f"{VIDEO}/XP/{video_in}", "Name") or ""
        num = name[-1:] if name[-1:].isdigit() else ""
        kind = "USB-C" if name.startswith("USB-C") else "USB-B"
        for h in self.usb_hosts:
            hn = self.get(f"{USB}/XP/{h}", "Name") or ""
            if hn.endswith(num) and kind in hn:
                return h
        return None
