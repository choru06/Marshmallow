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

    def test_inactive_heads_cannot_hide_duplicate_command_selectors(self):
        kwin = {"name": "DP-1", "id": 7, "connected": True, "enabled": True,
                "scale": 1.0, "rotation": 1}
        for inactive in (
            dict(kwin, enabled=False),
            dict(kwin, name="DP-2", enabled=False),
            dict(kwin, name="DP-2", connected=False, enabled=False),
            dict(kwin, id=8, connected=False, enabled=False),
        ):
            with self.subTest(inactive=inactive), self.assertRaises(ValueError):
                out.parse_outputs("kwin", json.dumps({"outputs": [kwin, inactive]}))
        inactive = dict(kwin, name="DP-2", id=8, enabled=False)
        self.assertEqual(out.parse_outputs("kwin", json.dumps({"outputs": [kwin, inactive]})),
                         [out.row("DP-1", 1, "normal", id=7)])
        for value in (None, 1, "false"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                out.parse_outputs("kwin", json.dumps({"outputs": [kwin, dict(inactive, connected=value)]}))

        hypr = {"name": "DP-1", "width": 1920, "height": 1080, "refreshRate": 60.0,
                "x": 0, "y": 0, "scale": 1.0, "transform": 0,
                "availableModes": ["1920x1080@60.00Hz"]}
        with self.assertRaises(ValueError):
            out.parse_outputs("hyprland", json.dumps([hypr, {"name": "DP-1", "disabled": True}]))
        self.assertEqual(len(out.parse_outputs("hyprland", json.dumps([hypr, {"name": "DP-2", "disabled": True}]))), 1)
        for value in (None, 0, "true"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                out.parse_outputs("hyprland", json.dumps([dict(hypr, disabled=value)]))

        active = "DP-1\n  Enabled: yes\n  Scale: 1.0\n  Transform: normal\n"
        for backend in ("wayfire", "labwc"):
            with self.subTest(backend=backend):
                for raw in (active + "DP-1\n  Enabled: no\n", "DP-1\n  Enabled: no\n" + active):
                    with self.assertRaises(ValueError):
                        out.parse_outputs(backend, raw)
                self.assertEqual(out.parse_outputs(backend, active + "DP-2\n  Enabled: no\n"),
                                 [out.row("DP-1", 1, "normal")])

    def test_duplicate_inactive_selector_rejected_before_preview_or_apply(self):
        active = {"name": "DP-1", "id": 7, "connected": True, "enabled": True,
                  "scale": 1.0, "rotation": 1}
        raw = json.dumps({"outputs": [active, dict(active, name="DP-2", enabled=False)]})
        env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": "kwin", "WAYLAND_DISPLAY": "test"}
        for args in (["--preview"], ["--output", "DP-1", "--rotation", "90", "--apply",
                                      "--gui-confirm", "--expected-state", "a" * 64]):
            with self.subTest(args=args), patch.dict(os.environ, env, clear=True), \
                 patch.object(out, "run", return_value=raw), \
                 patch.object(out, "managed_socket") as managed, \
                 patch.object(out, "apply_commands") as apply, \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(out.main(args), 1)
                managed.assert_not_called()
                apply.assert_not_called()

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


class OutputConfirmationOwnershipTests(unittest.TestCase):
    def test_confirmation_never_reacquires_a_changed_observation(self):
        for backend in ('kwin', 'hyprland', 'wayfire', 'labwc', 'marshmallow'):
            extra = ({'id': 7} if backend == 'kwin' else
                     {'mode': '1920x1080@60', 'position': '0x0'} if backend == 'hyprland' else {})
            original = out.row('DP-1', 1.0, 'normal', **extra)
            applied = dict(original, scale=1.5, rotation='90')
            for changed in (dict(applied, rotation='180'), dict(applied, scale=1.51),
                            OSError('observation unavailable')):
                with self.subTest(backend=backend, changed=changed):
                    observations = ([original] if backend in ('wayfire', 'labwc', 'marshmallow') else [])
                    observations += [applied, changed, applied, original]
                    with patch.object(out, 'single_output', side_effect=observations) as read, \
                         patch.object(out, 'apply_commands') as apply, \
                         patch.object(out, 'run'), patch.object(out.time, 'sleep') as sleep:
                        with self.assertRaisesRegex(ValueError, 'confirmation'):
                            out.transact(backend, original, 1.5, '90', 'lua', lambda: True)
                        self.assertEqual(apply.call_count, 1)
                        self.assertEqual(read.call_count, 3 if backend in ('wayfire', 'labwc', 'marshmallow') else 2)
                        sleep.assert_not_called()

    def test_initial_delayed_observation_still_allows_normal_confirmation_or_rollback(self):
        original = out.row('DP-1', 1.0, 'normal', id=7)
        # The compositor may round scale. Keep the exact verified state.
        applied = dict(original, scale=1.501, rotation='90')
        for keep in (True, False):
            with self.subTest(keep=keep):
                observations = [original, applied, applied]
                if not keep:
                    observations.append(original)
                with patch.object(out, 'single_output', side_effect=observations), \
                     patch.object(out, 'apply_commands') as apply, \
                     patch.object(out.time, 'sleep') as sleep:
                    self.assertEqual(out.transact('kwin', original, 1.5, '90', '', lambda: keep), keep)
                    self.assertEqual(apply.call_count, 1 if keep else 2)
                    sleep.assert_called_once_with(.2)


if __name__ == '__main__':
    unittest.main()
