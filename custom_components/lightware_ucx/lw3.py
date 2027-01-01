"""Minimal asyncio client for the Lightware LW3 protocol (raw TCP, port 6107).

LW3 is line based (CrLf). Every request we send carries a 4-hex-digit
signature so its response block can be told apart from asynchronous
CHG notifications produced by OPEN subscriptions:

    -> 0001#GET /V1/MEDIA/VIDEO/XP/O1.ConnectedSource
    <- {0001
    <- pw /V1/MEDIA/VIDEO/XP/O1.ConnectedSource=I2
    <- }
    <- CHG /V1/MEDIA/VIDEO/I1.SignalPresent=true      (any time)

This module has no Home Assistant imports so it can be exercised standalone.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 6107
REQUEST_TIMEOUT = 5.0
KEEPALIVE_INTERVAL = 30.0
RECONNECT_MIN, RECONNECT_MAX = 2.0, 15.0  # local device: retry often


class LW3Error(Exception):
    """An LW3 command was rejected by the device (pE / mE / mF / nE)."""


@dataclass
class LW3Response:
    lines: list[str] = field(default_factory=list)

    @property
    def properties(self) -> dict[str, str]:
        """`pr`/`pw` lines as {"/path.Prop": "value"}."""
        out = {}
        for line in self.lines:
            if line[:3] in ("pr ", "pw "):
                key, _, value = line[3:].partition("=")
                out[key] = unescape(value)
        return out

    @property
    def children(self) -> list[str]:
        """Child node paths from `n-` lines."""
        return [line[3:] for line in self.lines if line.startswith("n- ")]

    def raise_for_error(self) -> None:
        for line in self.lines:
            if line[:2] in ("pE", "mE", "mF", "nE"):
                raise LW3Error(line)


def unescape(value: str) -> str:
    out, it = [], iter(value)
    for ch in it:
        out.append(next(it, "") if ch == "\\" else ch)
    return "".join(out)


def escape(value: str) -> str:
    """Escape LW3 control characters in a value. Callers must reject CR/LF/TAB first."""
    return "".join("\\" + c if c in "\\{}#%()" else c for c in value)


class LW3Client:
    """Persistent LW3 connection with auto-reconnect and subscriptions."""

    def __init__(self, host: str, port: int = DEFAULT_PORT) -> None:
        self.host, self.port = host, port
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._pending: dict[str, tuple[asyncio.Future, LW3Response]] = {}
        self._sig = 0
        self._write_lock = asyncio.Lock()
        self._tasks: list[asyncio.Task] = []
        self._closing = False
        self._connected = asyncio.Event()
        self._lost = asyncio.Event()  # set when the link drops, wakes the supervisor
        self.subscriptions: list[str] = []
        self.on_change: Callable[[str, str], None] | None = None
        self.on_connection: Callable[[bool], None] | None = None
        # Awaited after every (re)connect, e.g. to re-read state.
        self.on_reconnect: Callable[[], object] | None = None

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    # -- lifecycle ---------------------------------------------------------

    async def connect(self) -> None:
        """Open the connection once; raises on failure (used by config flow / setup)."""
        await self._open()
        self._tasks.append(asyncio.create_task(self._supervise(), name=f"lw3-{self.host}"))

    async def close(self) -> None:
        self._closing = True
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        self._tasks.clear()
        await self._drop()

    async def _open(self) -> None:
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), REQUEST_TIMEOUT)
        self._read_task = asyncio.create_task(self._read_loop())
        self._lost.clear()
        self._connected.set()
        for path in self.subscriptions:
            await self.request(f"OPEN {path}")
        if self.on_connection:
            self.on_connection(True)

    async def _drop(self) -> None:
        was = self._connected.is_set()
        self._connected.clear()
        self._lost.set()
        task = getattr(self, "_read_task", None)
        if task and task is not asyncio.current_task():
            task.cancel()
        if self._writer:
            self._writer.close()
            with contextlib.suppress(Exception):
                await self._writer.wait_closed()
        self._reader = self._writer = None
        for fut, _ in self._pending.values():
            if not fut.done():
                fut.set_exception(ConnectionError("LW3 connection lost"))
        self._pending.clear()
        if was and self.on_connection:
            self.on_connection(False)

    async def _supervise(self) -> None:
        """Keepalive while up; reconnect with backoff while down."""
        delay = RECONNECT_MIN
        while not self._closing:
            if self.connected:
                # Sleep until the next keepalive, or wake at once if the read loop
                # sees the link drop, so reconnecting starts straight away.
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._lost.wait(), KEEPALIVE_INTERVAL)
                if not self.connected:
                    continue
                try:
                    await self.request("GET /.ProductName")
                except Exception as exc:  # noqa: BLE001
                    _LOGGER.warning("LW3 %s keepalive failed: %s", self.host, exc)
                    await self._drop()
                continue
            try:
                await self._open()
                _LOGGER.info("LW3 %s reconnected", self.host)
                delay = RECONNECT_MIN
                if self.on_reconnect:
                    await self.on_reconnect()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("LW3 %s reconnect failed: %s", self.host, exc)
                await self._drop()
                await asyncio.sleep(delay)
                delay = min(delay * 2, RECONNECT_MAX)

    # -- I/O ---------------------------------------------------------------

    async def _read_loop(self) -> None:
        block: str | None = None
        try:
            while True:
                raw = await self._reader.readline()
                if not raw:
                    raise ConnectionError("closed by device")
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if not line:
                    continue
                if line.startswith("CHG "):
                    key, _, value = line[4:].partition("=")
                    if self.on_change:
                        try:
                            self.on_change(key, unescape(value))
                        except Exception:  # noqa: BLE001
                            _LOGGER.exception("LW3 change handler failed for %s", line)
                elif line.startswith("{") and len(line) == 5:
                    block = line[1:]
                elif line == "}" and block is not None:
                    fut, resp = self._pending.pop(block, (None, None))
                    if fut and not fut.done():
                        fut.set_result(resp)
                    block = None
                elif block is not None and block in self._pending:
                    self._pending[block][1].lines.append(line)
                else:
                    _LOGGER.debug("LW3 %s unsolicited: %s", self.host, line)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            if not self._closing:
                _LOGGER.warning("LW3 %s connection lost: %s", self.host, exc)
            await self._drop()

    async def request(self, command: str, timeout: float = REQUEST_TIMEOUT) -> LW3Response:
        # LW3 is line based: a CR/LF inside a command would start a second,
        # unvetted command. Never send one, whatever the caller passed.
        if "\r" in command or "\n" in command:
            raise ValueError("LW3 command must be a single line")
        if not self._writer:
            raise ConnectionError("LW3 not connected")
        async with self._write_lock:
            self._sig = (self._sig + 1) % 0x10000
            sig = f"{self._sig:04x}"
            fut = asyncio.get_running_loop().create_future()
            self._pending[sig] = (fut, LW3Response())
            self._writer.write(f"{sig}#{command}\r\n".encode())
            await self._writer.drain()
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(sig, None)

    # -- helpers -----------------------------------------------------------

    async def get(self, path: str) -> LW3Response:
        return await self.request(f"GET {path}")

    async def get_value(self, prop: str) -> str | None:
        resp = await self.get(prop)
        resp.raise_for_error()
        return resp.properties.get(prop)

    async def set(self, prop: str, value: str) -> str | None:
        resp = await self.request(f"SET {prop}={value}")
        resp.raise_for_error()
        return resp.properties.get(prop)

    async def call(self, method: str, args: str = "") -> LW3Response:
        resp = await self.request(f"CALL {method}({args})")
        resp.raise_for_error()
        return resp

    async def subscribe(self, path: str) -> None:
        if path not in self.subscriptions:
            self.subscriptions.append(path)
        if self.connected:
            await self.request(f"OPEN {path}")
