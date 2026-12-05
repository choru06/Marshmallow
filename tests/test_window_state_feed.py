#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the window-state helper's report validation and Show Desktop handling.

Only pure functions are imported; nothing connects to D-Bus or KWin."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("windowstate", ROOT / "companion-shell/window-state/windowstate.py")
windowstate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(windowstate)


def screen(maximized=False, fullscreen=False, windows=1):
    return {"maximized": maximized, "fullscreen": fullscreen, "windows": windows}


class FeedTests(unittest.TestCase):
    def test_valid_reports(self):
        self.assertTrue(windowstate.valid_report({"screens": {}}))
        self.assertTrue(windowstate.valid_report({"screens": {"eDP-1": screen(True), "DP-2": screen()}}))

    def test_rejects_malformed_reports(self):
        for report in (None, [], {}, {"screens": []}, {"screens": {"": screen()}},
                       {"screens": {"eDP-1": {"maximized": 1, "fullscreen": False, "windows": 1}}},
                       {"screens": {"eDP-1": {"maximized": True, "fullscreen": False}}},
                       {"screens": {"eDP-1": {"maximized": True, "fullscreen": False, "windows": -1}}},
                       {"screens": {"eDP-1": {"maximized": True, "fullscreen": False, "windows": True}}},
                       {"screens": {f"o{n}": screen() for n in range(65)}}):
            self.assertFalse(windowstate.valid_report(report), report)

    def test_combine_passes_state_through(self):
        report = {"screens": {"eDP-1": screen(True, False, 2), "DP-2": screen(False, True, 1)}}
        self.assertEqual(windowstate.combine(report, False), {
            "ok": True, "showingDesktop": False,
            "screens": {"DP-2": screen(False, True, 1), "eDP-1": screen(True, False, 2)}})

    def test_show_desktop_clears_every_screen(self):
        report = {"screens": {"eDP-1": screen(True, True, 3)}}
        self.assertEqual(windowstate.combine(report, True), {
            "ok": True, "showingDesktop": True, "screens": {"eDP-1": screen(False, False, 0)}})



# Standalone transport tests run in the existing runtime-recovery CI job.
import asyncio
import json
import sys
import tempfile

sys.path.insert(0, str(ROOT / "companion-shell/standalone"))
from backend import HyprlandBackend, detect_backend, hyprland_path, normalize
from daemon import stream


class StandaloneTests(unittest.TestCase):
    def test_detection(self):
        self.assertEqual(detect_backend({"XDG_CURRENT_DESKTOP": "KDE"}), "kwin")
        self.assertEqual(detect_backend({"HYPRLAND_INSTANCE_SIGNATURE": "x",
                                         "XDG_CURRENT_DESKTOP": "KDE"}), "hyprland")
        self.assertEqual(detect_backend({"NIRI_SOCKET": "/tmp/niri"}), "niri")
        self.assertEqual(detect_backend({"MARSHMALLOW_COMPOSITOR": "labwc"}), "labwc")
        self.assertEqual(detect_backend({}), "unknown")
        with self.assertRaises(ValueError):
            detect_backend({"MARSHMALLOW_COMPOSITOR": "bogus"})
        with self.assertRaises(ValueError):
            hyprland_path({"XDG_RUNTIME_DIR": "/tmp", "HYPRLAND_INSTANCE_SIGNATURE": "../bad"})

    def test_normalization(self):
        client = {"address": "0xabc", "mapped": True, "class": "Firefox.desktop",
                  "monitor": 2, "workspace": {"id": 1}}
        result = normalize([client, {"mapped": False}], [{"id": 2, "name": "DP-1"}],
                           {"address": "0xabc"})
        self.assertEqual(result["windows"], [{"id": "0xabc", "appId": "firefox",
                         "output": "DP-1", "workspace": 1, "active": True}])
        self.assertEqual(result["outputs"], ["DP-1"])
        self.assertNotIn("maximize", result["capabilities"])
        with self.assertRaises(ValueError):
            normalize([client, client], [], {})
        with self.assertRaises(ValueError):
            normalize({}, [], {})


class StandaloneSocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_event_stream_deduplicates_and_disconnects(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            requests = []
            records = asyncio.Queue()
            connected = asyncio.Queue()
            clients = [{"address": "0xabc", "mapped": True, "class": "Browser",
                        "monitor": 2, "workspace": {"id": 1}}]

            async def command(reader, writer):
                request = (await reader.read(100)).decode()
                requests.append(request)
                reply = {"j/clients": clients, "j/monitors": [{"id": 2, "name": "DP-1"}],
                         "j/activewindow": {"address": "0xabc"}}[request]
                writer.write(json.dumps(reply).encode())
                await writer.drain()
                writer.close()
                await writer.wait_closed()

            async def events(reader, writer):
                await connected.put(writer)
                await reader.read()
                writer.close()
                await writer.wait_closed()

            command_server = await asyncio.start_unix_server(command, str(path / ".socket.sock"))
            event_server = await asyncio.start_unix_server(events, str(path / ".socket2.sock"))
            async with command_server, event_server:
                task = asyncio.create_task(stream(HyprlandBackend(path), records.put_nowait))
                writer = await asyncio.wait_for(connected.get(), 2)
                try:
                    first = await asyncio.wait_for(records.get(), 2)
                    self.assertTrue(first["ok"])
                    self.assertEqual(len(requests), 3)
                    writer.write(b"activewindowv2>>abc\n")
                    await writer.drain()
                    for _ in range(100):
                        if len(requests) >= 6:
                            break
                        await asyncio.sleep(0.01)
                    self.assertEqual(len(requests), 6)
                    clients.clear()
                    writer.write(b"closewindow>>abc\n")
                    await writer.drain()
                    second = await asyncio.wait_for(records.get(), 2)
                    self.assertEqual(second["windows"], [])
                    self.assertTrue(records.empty())
                    writer.close()
                    await writer.wait_closed()
                    with self.assertRaises(ConnectionError):
                        await asyncio.wait_for(task, 2)
                finally:
                    writer.close()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
