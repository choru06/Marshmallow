#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Display recovery: invalid backend observations and suspend-safe confirmation."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('outputctl', ROOT / 'companion-shell/standalone/outputctl.py')
out = importlib.util.module_from_spec(spec)
spec.loader.exec_module(out)


class OutputSafetyTests(unittest.TestCase):
    def test_confirmation_never_accepts_after_suspend(self):
        read, write = os.pipe()
        clock = [100.0]
        try:
            os.write(write, b'KEEP\n')
            def resumed(*args):
                clock[0] += 30
                return ([read], [], [])
            with patch.object(out.time, 'clock_gettime', side_effect=lambda _: clock[0]), \
                 patch.object(out.time, 'monotonic', return_value=100.0), \
                 patch.object(out.select, 'select', side_effect=resumed), \
                 patch.object(out.os, 'read', wraps=os.read) as receive:
                self.assertFalse(out.read_confirmation(read))
                receive.assert_not_called()
        finally:
            os.close(read)
            os.close(write)

    def test_wait_rechecks_boottime_without_input_after_resume(self):
        clock = [100.0]
        waits = []
        def resume(*args):
            waits.append(args[-1])
            clock[0] += 30
            return ([], [], [])
        with patch.object(out.time, 'clock_gettime', side_effect=lambda _: clock[0]), \
             patch.object(out.time, 'monotonic', return_value=100.0), \
             patch.object(out.select, 'select', side_effect=resume):
            self.assertFalse(out.read_confirmation(7))
        self.assertEqual(len(waits), 1)
        self.assertLessEqual(waits[0], .25)

    def test_empty_poll_does_not_cancel_a_valid_confirmation(self):
        read, write = os.pipe()
        clock = [100.0]
        try:
            os.write(write, b'KEEP\n')
            def poll(*args):
                clock[0] += args[-1]
                return ([], [], []) if clock[0] < 100.5 else ([read], [], [])
            with patch.object(out.time, 'clock_gettime', side_effect=lambda _: clock[0]), \
                 patch.object(out.time, 'monotonic', side_effect=lambda: clock[0]), \
                 patch.object(out.select, 'select', side_effect=poll):
                self.assertTrue(out.read_confirmation(read))
        finally:
            os.close(read)
            os.close(write)

    def test_malformed_backend_container_is_rejected(self):
        for backend, value in [('kwin', {'outputs': {}}), ('kwin', {'outputs': [None]}),
                               ('niri', []), ('niri', {'DP-1': None}),
                               ('hyprland', {}), ('hyprland', [None])]:
            with self.subTest(backend=backend, value=value), self.assertRaises(ValueError):
                out.parse_outputs(backend, json.dumps(value))

    def test_ambiguous_json_and_numeric_rotation_are_rejected(self):
        kwin = {'name': 'DP-1', 'id': 1, 'connected': True, 'enabled': True,
                'scale': 1.0, 'rotation': 1}
        for rotation in (True, 1.0):
            with self.subTest(rotation=rotation), self.assertRaises(ValueError):
                out.parse_outputs('kwin', json.dumps({'outputs': [dict(kwin, rotation=rotation)]}))
        raw = json.dumps({'outputs': [kwin]}).replace('"rotation": 1', '"rotation": 2, "rotation": 1')
        with self.assertRaises(ValueError):
            out.parse_outputs('kwin', raw)
        hypr = {'name': 'DP-1', 'width': 1920, 'height': 1080, 'refreshRate': 60.0,
                'x': 0, 'y': 0, 'scale': 1.0, 'transform': False,
                'availableModes': ['1920x1080@60.00Hz']}
        with self.assertRaises(ValueError):
            out.parse_outputs('hyprland', json.dumps([hypr]))

    def test_duplicate_wlr_fields_do_not_authorize_changes(self):
        raw = 'DP-1\n  Enabled: yes\n  Enabled: no\n  Transform: normal\n  Scale: 1.0\n'
        for backend in ('wayfire', 'labwc'):
            with self.subTest(backend=backend), self.assertRaises(ValueError):
                out.parse_outputs(backend, raw)

    def test_huge_numeric_values_are_rejected_without_overflow(self):
        self.assertFalse(out.valid_scale(10 ** 400))
        hypr = {'name': 'DP-1', 'width': 1920, 'height': 1080, 'refreshRate': 10 ** 400,
                'x': 0, 'y': 0, 'scale': 1.0, 'transform': 0,
                'availableModes': ['1920x1080@60.00Hz']}
        with self.assertRaises(ValueError):
            out.parse_outputs('hyprland', json.dumps([hypr]))

    def test_niri_requires_matching_map_key_and_integral_mode(self):
        valid={"name":"DP-1","current_mode":0,"logical":{"scale":1.0,"transform":"Normal"}}
        self.assertEqual(out.parse_outputs("niri",json.dumps({"DP-1":valid})),[out.row("DP-1",1.0,"normal")])
        for data in ({"DP-2":valid}, {"DP-1":dict(valid,current_mode=True)},
                     {"DP-1":dict(valid,current_mode=-1)}, {"DP-1":dict(valid,current_mode=1.5)},
                     {"DP-2":dict(valid,current_mode=None)}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                out.parse_outputs("niri",json.dumps(data))

    def test_malformed_preview_fails_without_traceback_or_write(self):
        env = {'MARSHMALLOW_STANDALONE': '1', 'MARSHMALLOW_COMPOSITOR': 'kwin', 'WAYLAND_DISPLAY': 'test'}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(out, 'run', return_value='{"outputs":[null]}'), \
             patch.object(out, 'managed_socket') as managed, \
             patch.object(out, 'apply_commands') as apply, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(out.main(['--preview']), 1)
            managed.assert_not_called()
            apply.assert_not_called()
            self.assertIn('Output control failed', errors.getvalue())


if __name__ == '__main__':
    unittest.main()
