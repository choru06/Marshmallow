#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Drive the real KWin feed lifecycle with deterministic D-Bus/GLib doubles."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('windowstate', ROOT / 'companion-shell/window-state/windowstate.py')
feed = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(feed)
REPORT = {'screens': {'DP-1': {'maximized': True, 'fullscreen': True, 'windows': 2}}}


class BusError(Exception):
    pass


class Boolean(int):
    pass


class Harness:
    def __init__(self, exercise, replies):
        self.exercise = exercise
        self.replies = iter(replies)
        self.owner = ':1.7'
        self.loaded = set()
        self.get_calls = []
        self.records = []
        self.timers = {}
        self.receiver = None
        self.removed = False

    def modules(self):
        dbus = ModuleType('dbus')
        service = ModuleType('dbus.service')
        mainloop = ModuleType('dbus.mainloop')
        glib = ModuleType('dbus.mainloop.glib')
        gi = ModuleType('gi')
        repository = ModuleType('gi.repository')
        harness = self

        class Object:
            def __init__(self, *_):
                harness.receiver = self

            def remove_from_connection(self):
                harness.removed = True

        service.Object = Object
        service.BusName = lambda *args, **kwargs: object()
        service.method = lambda *args, **kwargs: lambda function: function
        dbus.service = service
        dbus.mainloop = mainloop
        mainloop.glib = glib
        glib.DBusGMainLoop = lambda **_: None
        dbus.Boolean = Boolean
        dbus.DBusException = BusError
        dbus.exceptions = SimpleNamespace(DBusException=BusError, NameExistsException=BusError)
        dbus.bus = SimpleNamespace(BusConnection=lambda _: self)
        dbus.Interface = lambda obj, _: obj
        gi.repository = repository
        repository.GLib = SimpleNamespace(MainLoop=lambda: SimpleNamespace(run=lambda: self.exercise(self), quit=lambda: None),
                                         timeout_add=self.timeout_add, usleep=lambda _: None,
                                         unix_signal_add=lambda *_: None, PRIORITY_HIGH=0)
        return {'dbus': dbus, 'dbus.service': service, 'dbus.mainloop': mainloop,
                'dbus.mainloop.glib': glib, 'gi': gi, 'gi.repository': repository}

    def timeout_add(self, interval, callback, *args):
        self.timers[interval] = lambda: callback(*args)
        return interval

    def get_name_owner(self, _):
        return self.owner

    def get_object(self, owner, path, introspect=False):
        return SimpleNamespace(Get=lambda *args, **kwargs: self.get(owner),
                               isScriptLoaded=lambda *args, **kwargs: owner in self.loaded,
                               loadScript=lambda *args, **kwargs: self.load(owner),
                               unloadScript=lambda *args, **kwargs: self.loaded.discard(owner),
                               run=lambda **_: None, start=lambda **_: None)

    def get(self, owner):
        self.get_calls.append(owner)
        value = next(self.replies)
        if isinstance(value, Exception):
            raise value
        return value

    def load(self, owner):
        self.loaded.add(owner)
        return 1

    def add_signal_receiver(self, callback, **_):
        self.signal = callback

    def report(self, owner=None):
        self.receiver.Update(json.dumps(REPORT), sender=owner or self.owner)

    def check(self):
        assert self.timers[1500]() is True

    def run(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / 'windowstate.js'
            script.touch()
            with patch.dict(sys.modules, self.modules()), \
                 patch.dict(os.environ, {'DBUS_SESSION_BUS_ADDRESS': 'fixture'}), \
                 patch.object(feed, 'SCRIPT_PATH', script), \
                 patch.object(feed, 'die_with_parent'), \
                 patch.object(feed, 'emit', side_effect=lambda value: self.records.append(value) or True):
                result = feed.main()
        return result


class KWinRecoveryTests(unittest.TestCase):
    def test_unknown_show_desktop_is_not_a_successful_report(self):
        for value in (None, 0, 'false'):
            with self.subTest(value=value):
                self.assertEqual(feed.combine(REPORT, value), {'ok': False, 'error': 'show-desktop-unavailable'})
        self.assertEqual(feed.combine(REPORT, False), {'ok': True, 'showingDesktop': False, **REPORT})
        self.assertEqual(feed.combine(REPORT, True)['screens']['DP-1'],
                         {'maximized': False, 'fullscreen': False, 'windows': 0})

    def test_failed_initial_property_recovers_without_reloading_script(self):
        def exercise(h):
            h.report()
            self.assertEqual(h.records, [{'ok': False, 'error': 'show-desktop-unavailable'}])
            h.check()  # retry also fails, error output is deduplicated
            self.assertEqual(len(h.records), 1)
            h.check()  # fresh property becomes available
            self.assertTrue(h.records[-1]['showingDesktop'])
            self.assertEqual(h.records[-1]['screens']['DP-1']['windows'], 0)
            h.check()  # a healthy feed needs no extra property poll
            self.assertEqual(h.get_calls, [':1.7'] * 3)
            h.signal(Boolean(False), sender=h.owner)
            self.assertEqual(h.records[-1], {'ok': True, 'showingDesktop': False, **REPORT})
        h = Harness(exercise, [BusError(), BusError(), Boolean(True)])
        self.assertEqual(h.run(), 0)
        self.assertTrue(h.removed)

    def test_malformed_signals_fail_closed_and_foreign_sender_is_ignored(self):
        def exercise(h):
            h.report()
            self.assertTrue(h.records[-1]['ok'])
            h.signal('false', sender=':1.99')
            self.assertEqual(len(h.records), 1)
            h.signal('false', sender=h.owner)
            self.assertEqual(h.records[-1], {'ok': False, 'error': 'show-desktop-unavailable'})
            h.check()
            self.assertEqual(h.records[-1], {'ok': True, 'showingDesktop': False, **REPORT})
        h = Harness(exercise, [Boolean(True), Boolean(False)])
        self.assertEqual(h.run(), 0)

    def test_owner_replacement_cannot_reuse_previous_desktop_state(self):
        def exercise(h):
            h.report()
            self.assertTrue(h.records[-1]['showingDesktop'])
            h.owner = ':1.8'
            h.check()
            h.report()
            self.assertEqual(h.records[-1], {'ok': False, 'error': 'show-desktop-unavailable'})
            h.signal(Boolean(True), sender=':1.7')
            self.assertFalse(h.records[-1]['ok'])
            h.check()
            self.assertEqual(h.records[-1], {'ok': True, 'showingDesktop': False, **REPORT})
            self.assertEqual(h.get_calls, [':1.7', ':1.8', ':1.8'])
        h = Harness(exercise, [Boolean(True), 1, Boolean(False)])
        self.assertEqual(h.run(), 0)

    def test_report_decoder_rejects_invalid_utf8_and_nonstandard_constants(self):
        for payload in (None, '\ud800', '{"screens":{"\\ud800":{"maximized":true,"fullscreen":true,"windows":1}}}',
                        '{"screens":{},"extra":NaN}', '{"screens":{},"extra":Infinity}',
                        '{"screens":{},"screens":{}}', '한' * 23000):
            with self.subTest(payload=repr(payload)[:80]):
                self.assertIsNone(feed.decode_report(payload))
        valid = {'screens': {'한글-1': REPORT['screens']['DP-1']}}
        self.assertEqual(feed.decode_report(json.dumps(valid, ensure_ascii=False)), valid)


if __name__ == '__main__':
    unittest.main()
