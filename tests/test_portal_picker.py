# SPDX-License-Identifier: MIT
"""Portal request lifecycle with a deterministic D-Bus/GLib test double."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import portal_picker as picker


class Variant:
    def __init__(self, signature, value=None):
        self.signature, self.value = signature, value

    def unpack(self):
        return self.value


class Loop:
    def __init__(self, bus):
        self.bus = bus

    def run(self):
        if self.bus.response is None:
            self.bus.timer()
        else:
            self.bus.deliver()

    def quit(self):
        pass


class FakeBus:
    def __init__(self, response=(0, {'uris': ['file:///tmp/my%20photo.png']})):
        self.response = response
        self.calls = []
        self.callback = None
        self.version = 4
        self.handle_override = None
        self.immediate = False
        self.open_error = False
        self.closed = False

    def get_unique_name(self):
        return ':1.42'

    def call_sync(self, name, path, interface, method, parameters, reply_type, flags, timeout, cancellable):
        self.calls.append((name, path, interface, method, parameters, flags))
        if method == 'GetNameOwner':
            return Variant('(s)', (':1.7',))
        if method == 'Get':
            return Variant('(v)', (self.version,))
        if method in ('OpenFile', 'Screenshot'):
            if self.callback is None:
                raise AssertionError('subscribe before request')
            if self.open_error:
                raise FakeError('open failed')
            if self.immediate:
                self.deliver()
            return Variant('(o)', (self.handle_override or self.path,))
        if method == 'Close':
            return Variant('()', ())
        raise AssertionError(method)

    def signal_subscribe(self, name, interface, member, path, arg0, flags, callback, data):
        self.path, self.callback = path, callback
        self.subscribed = (name, interface, member, path)
        return 9

    def signal_unsubscribe(self, subscription):
        assert subscription == 9
        self.callback = None

    def deliver(self):
        self.callback(self, ':1.7', self.path, picker.REQUEST, 'Response', Variant('(ua{sv})', self.response), None)


class FakeError(Exception):
    pass


class FakeGio:
    class DBusCallFlags:
        NO_AUTO_START = 1

    class DBusSignalFlags:
        NONE = 0


class FakeGLib:
    Error = FakeError
    Variant = Variant
    VariantType = Variant

    def __init__(self, bus):
        self.bus = bus

    def MainLoop(self):
        return Loop(self.bus)

    def timeout_add(self, delay, callback):
        self.bus.timer = callback
        return 13

    def source_remove(self, timer):
        assert timer == 13


class PortalPickerTests(unittest.TestCase):
    def request(self, bus):
        return picker.request_file(bus, FakeGio, FakeGLib(bus), 'palette')

    def test_request_subscribes_before_call_and_validates_immediate_response(self):
        bus = FakeBus()
        bus.immediate = True
        self.assertEqual(self.request(bus), Path('/tmp/my photo.png'))
        self.assertEqual([call[3] for call in bus.calls], ['GetNameOwner', 'Get', 'OpenFile'])
        name, interface, member, path = bus.subscribed
        self.assertEqual((name, interface, member), (':1.7', picker.REQUEST, 'Response'))
        self.assertTrue(path.startswith('/org/freedesktop/portal/desktop/request/1_42/mm_'))
        options = bus.calls[-1][4].unpack()[2]
        self.assertFalse(options['multiple'].unpack())
        self.assertTrue(all(call[-1] == 1 for call in bus.calls))
        self.assertIsNone(bus.callback)

    def test_cancel_denial_and_invalid_uris_never_return_selection(self):
        for response in ((1, {}), (2, {}), (0, {'uris': []}),
                         (0, {'uris': ['file:///tmp/a', 'file:///tmp/b']}),
                         (0, {'uris': ['https://example.org/a.png']}),
                         (0, {'uris': ['file://remote/tmp/a.png']}),
                         (0, {'uris': ['file:///tmp/a%00.png']}),
                         (0, {'uris': ['file:///tmp/a%0A.png']})):
            with self.subTest(response=response), self.assertRaises(ValueError):
                self.request(FakeBus(response))

    def test_timeout_wrong_handle_and_failed_open_close_own_request(self):
        for mode in ('timeout', 'wrong-handle', 'error'):
            bus = FakeBus(None)
            if mode == 'wrong-handle':
                bus.handle_override = '/unrelated/request'
            if mode == 'error':
                bus.open_error = True
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.request(bus)
            self.assertEqual(bus.calls[-1][3], 'Close')
            self.assertEqual(bus.calls[-1][1], bus.path)
            self.assertEqual(bus.calls[-1][0], ':1.7')
            self.assertIsNone(bus.callback)

    def test_unavailable_version_does_not_open(self):
        bus = FakeBus()
        bus.version = 0
        with self.assertRaises(picker.PortalUnavailable):
            self.request(bus)
        self.assertEqual([call[3] for call in bus.calls], ['GetNameOwner', 'Get'])

    def test_fallback_only_before_request_and_preserves_local_path(self):
        with patch.object(picker, 'portal_select', side_effect=picker.PortalUnavailable), \
             patch.object(picker.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '/tmp/ photo .png\n')) as run:
            self.assertEqual(picker.pick_image('wallpaper'), Path('/tmp/ photo .png'))
            self.assertEqual(run.call_args.args[0][0], 'zenity')
        for error in (ValueError('cancelled'), ValueError('timeout')):
            with patch.object(picker, 'portal_select', side_effect=error), \
                 patch.object(picker.subprocess, 'run') as run, self.assertRaises(ValueError):
                picker.pick_image('palette')
            run.assert_not_called()

    def test_invalid_local_paths_and_unknown_kind(self):
        for value in ('relative.png', '/tmp/a\nb', '/tmp/a\x00b', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                picker.local_selection(value)
        with patch.object(picker, 'portal_select') as portal, self.assertRaises(ValueError):
            picker.pick_image('unknown')
        portal.assert_not_called()


if __name__ == '__main__':
    unittest.main()
