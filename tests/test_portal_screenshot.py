# SPDX-License-Identifier: MIT
"""Regression tests for opt-in portal screenshots, without a real screen."""
from pathlib import Path
import unittest

from test_portal_picker import FakeBus, FakeGio, FakeGLib, picker


class ScreenshotTests(unittest.TestCase):
    def test_screenshot_is_interactive_and_does_not_invent_target(self):
        bus = FakeBus((0, {'uri': 'file:///tmp/screen%20shot.png'}))
        bus.immediate = True
        self.assertEqual(picker.request_screenshot(bus, FakeGio, FakeGLib(bus), lambda: False),
                         Path('/tmp/screen shot.png'))
        call = bus.calls[-1]
        self.assertEqual((call[2], call[3]), (picker.SCREENSHOT, 'Screenshot'))
        parent, options = call[4].unpack()
        self.assertEqual(parent, '')
        self.assertTrue(options['interactive'].unpack())
        self.assertNotIn('target', options)
        self.assertNotIn('cursor', options)

    def test_cancel_and_denial_are_not_retried(self):
        for code, error in ((1, picker.PortalCancelled), (2, ValueError)):
            bus = FakeBus((code, {}))
            bus.immediate = True
            with self.assertRaises(error):
                picker.request_screenshot(bus, FakeGio, FakeGLib(bus), lambda: False)
            self.assertEqual([call[3] for call in bus.calls], ['GetNameOwner', 'Get', 'Screenshot'])

    def test_version_one_is_not_interactive_and_never_submits(self):
        bus = FakeBus()
        bus.version = 1
        with self.assertRaises(picker.PortalUnavailable):
            picker.request_screenshot(bus, FakeGio, FakeGLib(bus), lambda: False)
        self.assertEqual([call[3] for call in bus.calls], ['GetNameOwner', 'Get'])

    def test_cancellation_before_request_never_submits(self):
        bus = FakeBus()
        with self.assertRaises(picker.PortalCancelled):
            picker.request_screenshot(bus, FakeGio, FakeGLib(bus), lambda: True)
        self.assertFalse(any(call[3] == 'Screenshot' for call in bus.calls))

    def test_cancellation_while_waiting_closes_own_request(self):
        bus = FakeBus(None)
        checks = iter((False, False, True, True))
        def cancelled():
            return next(checks)
        with self.assertRaises(picker.PortalCancelled):
            picker.request_screenshot(bus, FakeGio, FakeGLib(bus), cancelled)
        self.assertEqual(bus.calls[-1][3], 'Close')
        self.assertEqual(bus.calls[-1][1], bus.path)

    def test_bad_screenshot_uri_is_rejected(self):
        for uri in ('https://example.org/a.png', 'file://remote/tmp/a.png', 'file:///tmp/a%00.png'):
            bus = FakeBus((0, {'uri': uri}))
            bus.immediate = True
            with self.assertRaises(ValueError):
                picker.request_screenshot(bus, FakeGio, FakeGLib(bus), lambda: False)


if __name__ == '__main__':
    unittest.main()
