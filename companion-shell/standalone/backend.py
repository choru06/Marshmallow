# SPDX-License-Identifier: MIT
"""Read-only compositor boundary for the standalone shell (protocol v1)."""
from abc import ABC, abstractmethod
import asyncio
import json
import os
from pathlib import Path
import re

VERSION = 1
LIMIT = 4 * 1024 * 1024
TIMEOUT = 3
BACKENDS = ("kwin", "hyprland", "niri", "labwc")


def detect_backend(env=None):
    env = os.environ if env is None else env
    override = env.get("MARSHMALLOW_COMPOSITOR", "").strip().lower()
    if override:
        if override not in BACKENDS:
            raise ValueError("unknown compositor override")
        return override
    # Native IPC identifiers outrank potentially inherited desktop labels.
    if env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    if env.get("NIRI_SOCKET"):
        return "niri"
    desktop = env.get("XDG_CURRENT_DESKTOP", "").lower().split(":")
    for key, backend in (("hyprland", "hyprland"), ("niri", "niri"),
                         ("labwc", "labwc"), ("kde", "kwin"), ("plasma", "kwin")):
        if key in desktop:
            return backend
    return "unknown"


def envelope(backend, ok, **fields):
    return {"version": VERSION, "backend": backend, "ok": ok, **fields}


class WindowBackend(ABC):
    """Snapshot and change notifications. IDs are opaque and session-scoped."""

    @abstractmethod
    async def snapshot(self):
        """Return a complete normalized snapshot, or raise on transport failure."""

    @abstractmethod
    async def events(self):
        """Yield change notifications until the connection is lost."""
        # Keep the abstract method an async generator.
        if False:
            yield None


def hyprland_path(env=None):
    env = os.environ if env is None else env
    signature = env.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    runtime = Path(env.get("XDG_RUNTIME_DIR", ""))
    if not runtime.is_absolute() or not re.fullmatch(r"[A-Za-z0-9_-]+", signature):
        raise ValueError("missing or invalid Hyprland session")
    return runtime / "hypr" / signature


def normalize(clients, monitors, active):
    """Avoid guessing visibility, maximization or minimize support."""
    if not isinstance(clients, list) or not isinstance(monitors, list) or not isinstance(active, dict):
        raise ValueError("invalid compositor snapshot")
    outputs = {}
    for monitor in monitors:
        if not isinstance(monitor, dict):
            raise ValueError("invalid monitor")
        ident, name = monitor.get("id"), monitor.get("name")
        if type(ident) is not int or not isinstance(name, str) or not name:
            raise ValueError("invalid monitor identity")
        outputs[ident] = name
    windows = []
    seen = set()
    active_id = active.get("address")
    for client in clients:
        if not isinstance(client, dict):
            raise ValueError("invalid window")
        if client.get("mapped") is not True or client.get("hidden") is True:
            continue
        ident = client.get("address")
        if not isinstance(ident, str) or not re.fullmatch(r"0x[0-9a-fA-F]+", ident):
            raise ValueError("invalid window identity")
        if ident in seen:
            raise ValueError("duplicate window")
        seen.add(ident)
        app = client.get("class", "")
        monitor = client.get("monitor")
        workspace = client.get("workspace")
        workspace_id = workspace.get("id") if isinstance(workspace, dict) else None
        windows.append({"id": ident,
                        "appId": app.removesuffix(".desktop").lower() if isinstance(app, str) else "",
                        "output": outputs.get(monitor) if type(monitor) is int else None,
                        "workspace": workspace_id if type(workspace_id) is int else None,
                        "active": ident == active_id})
    return {"windows": sorted(windows, key=lambda item: item["id"]),
            "outputs": sorted(set(outputs.values())),
            "capabilities": ["window-list", "active-window", "output-list"]}


class HyprlandBackend(WindowBackend):
    """Native UNIX sockets: no hyprctl, shell execution, or idle polling."""

    def __init__(self, path):
        self.path = Path(path)

    async def _request(self, command):
        async def exchange():
            reader, writer = await asyncio.open_unix_connection(str(self.path / ".socket.sock"))
            try:
                writer.write(command.encode("ascii"))
                await writer.drain()
                data = bytearray()
                while True:
                    chunk = await reader.read(65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > LIMIT:
                        raise ValueError("oversized compositor response")
                return json.loads(data)
            finally:
                writer.close()
        return await asyncio.wait_for(exchange(), TIMEOUT)

    async def snapshot(self):
        # The three queries are not atomic; a subsequent event repairs races.
        clients = await self._request("j/clients")
        monitors = await self._request("j/monitors")
        active = await self._request("j/activewindow")
        return normalize(clients, monitors, active)

    async def events(self):
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(self.path / ".socket2.sock")), TIMEOUT)
        try:
            # Subscribe before the initial snapshot, preventing a startup gap.
            yield None
            while True:
                line = await reader.readline()
                if not line:
                    raise ConnectionError("compositor disconnected")
                event, sep, _ = line.partition(b">>")
                if sep and event.startswith((b"activewindow", b"openwindow", b"closewindow",
                                              b"movewindow", b"monitor", b"workspace",
                                              b"focusedmon", b"changefloatingmode",
                                              b"fullscreen", b"windowtitle", b"activespecial",
                                              b"configreloaded")):
                    yield None
        finally:
            writer.close()
