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


if __name__ == "__main__":
    unittest.main()
