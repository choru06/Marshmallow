#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in foreground state daemon; JSON lines on stdout, no UI integration yet."""
import asyncio
import json
import sys

from backend import HyprlandBackend, detect_backend, envelope, hyprland_path


def emit(payload):
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), flush=True)


async def stream(backend, publish=emit):
    previous = None
    events = backend.events()
    try:
        async for _ in events:
            current = envelope("hyprland", True, **await backend.snapshot())
            if current != previous:
                publish(current)
                previous = current
    finally:
        await events.aclose()


async def run():
    try:
        name = detect_backend()
    except ValueError:
        emit(envelope("unknown", False, error="invalid-override"))
        return 2
    if name != "hyprland":
        emit(envelope(name, False, error="adapter-unimplemented"))
        return 2
    delay = 0.25
    while True:
        try:
            adapter = HyprlandBackend(hyprland_path())
            await stream(adapter)
        except ValueError:
            emit(envelope(name, False, error="invalid-session-or-response"))
        except (OSError, asyncio.TimeoutError):
            emit(envelope(name, False, error="disconnected"))
        await asyncio.sleep(delay)
        delay = min(delay * 2, 8)


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(run()))
    except (KeyboardInterrupt, BrokenPipeError):
        sys.exit(0)
