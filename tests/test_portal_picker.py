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
        if self.bus.owner_transition is not None:
            self.bus.change_owner(*self.bus.owner_transition)
            if self.bus.response is not None:
                self.bus.deliver()
            if not self.bus.quit_called:
                self.bus.timer()
        elif self.bus.response is None:
            self.bus.timer()
        else:
            self.bus.deliver()

    def quit(self):
        self.bus.quit_called = True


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
        self.owner_callback = None
        self.owner_transition = None
        self.owner_after_probe = ':1.7'
        self.owner_reads = 0
        self.quit_called = False

    def get_unique_name(self):
        return ':1.42'

    def call_sync(self, name, path, interface, method, parameters, reply_type, flags, timeout, cancellable):
        self.calls.append((name, path, interface, method, parameters, flags))
        if method == 'GetNameOwner':
            self.owner_reads += 1
            return Variant('(s)', (':1.7' if self.owner_reads == 1 else self.owner_after_probe,))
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
        if member == 'NameOwnerChanged':
            assert (name, interface, path, arg0) == (picker.BUS, picker.BUS, picker.BUS_PATH, picker.PORTAL)
            self.owner_callback = callback
            return 10
        self.path, self.callback = path, callback
        self.subscribed = (name, interface, member, path)
        return 9

    def signal_unsubscribe(self, subscription):
        if subscription == 10:
            self.owner_callback = None
        else:
            assert subscription == 9
            self.callback = None

    def change_owner(self, old, new):
        if self.owner_callback is not None:
            self.owner_callback(self, picker.BUS, picker.BUS_PATH, picker.BUS,
                                'NameOwnerChanged', Variant('(sss)', (picker.PORTAL, old, new)), None)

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
        self.assertEqual([call[3] for call in bus.calls], ['GetNameOwner', 'Get', 'GetNameOwner', 'OpenFile', 'GetNameOwner'])
        name, interface, member, path = bus.subscribed
        self.assertEqual((name, interface, member), (':1.7', picker.REQUEST, 'Response'))
        self.assertTrue(path.startswith('/org/freedesktop/portal/desktop/request/1_42/mm_'))
        options = next(call for call in bus.calls if call[3] == 'OpenFile')[4].unpack()[2]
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

    def test_pinned_session_rejects_new_owner_or_caller_before_submission(self):
        for pinned in ((':1.8', ':1.42'), (':1.7', ':1.43')):
            bus = FakeBus()
            with self.assertRaisesRegex(ValueError, 'Portal service changed'):
                picker.request_portal(bus, FakeGio, FakeGLib(bus), picker.CHOOSER, 1,
                                      'OpenFile', '(ssa{sv})', ('', 'Test'), {},
                                      picker.selected_uri, pinned=pinned)
            self.assertEqual([call[3] for call in bus.calls], ['GetNameOwner', 'Get'])
            self.assertIsNone(bus.callback)
            self.assertIsNone(bus.owner_callback)

    def test_owner_disappears_while_waiting_without_timeout(self):
        for new_owner in ('', ':1.8'):
            with self.subTest(new_owner=new_owner):
                bus = FakeBus(None)
                bus.owner_transition = (':1.7', new_owner)
                with self.assertRaisesRegex(ValueError, 'Portal service changed'):
                    self.request(bus)
                self.assertTrue(bus.quit_called)
                self.assertIsNone(bus.callback)
                self.assertIsNone(bus.owner_callback)
                self.assertEqual(bus.calls[-1][3], 'Close')
                self.assertEqual(bus.calls[-1][0], ':1.7')

    def test_late_response_after_owner_loss_is_rejected(self):
        bus = FakeBus()
        bus.owner_transition = (':1.7', ':1.8')
        with self.assertRaisesRegex(ValueError, 'Portal service changed'):
            self.request(bus)
        self.assertIsNone(bus.owner_callback)
        self.assertEqual([call[3] for call in bus.calls].count('OpenFile'), 1)

    def test_owner_changed_before_submit_does_not_open_or_fallback(self):
        bus = FakeBus()
        bus.owner_after_probe = ':1.8'
        with patch.object(picker, 'portal_select', side_effect=lambda kind: self.request(bus)), \
             patch.object(picker.subprocess, 'run') as fallback, self.assertRaisesRegex(ValueError, 'Portal service changed'):
            picker.pick_image('palette')
        fallback.assert_not_called()
        self.assertNotIn('OpenFile', [call[3] for call in bus.calls])
        self.assertNotIn('Close', [call[3] for call in bus.calls])
        self.assertIsNone(bus.callback)
        self.assertIsNone(bus.owner_callback)

    def test_owner_changed_before_return_rejects_queued_response(self):
        bus = FakeBus()
        original = bus.deliver
        def deliver():
            original()
            bus.owner_after_probe = ':1.8'
        bus.deliver = deliver
        with self.assertRaisesRegex(ValueError, 'Portal service changed'):
            self.request(bus)
        self.assertIsNone(bus.owner_callback)

    def test_unrelated_owner_transition_does_not_cancel(self):
        bus = FakeBus()
        bus.owner_transition = (':1.99', ':1.8')
        self.assertEqual(self.request(bus), Path('/tmp/my photo.png'))
        self.assertIsNone(bus.owner_callback)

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

    def test_expired_response_is_never_accepted_even_before_timer_runs(self):
        for method in ('OpenFile', 'Screenshot', 'Start'):
            with self.subTest(method=method):
                bus = FakeBus()
                now = [100.0]
                original = bus.deliver
                def deliver():
                    now[0] = 190.0
                    original()
                bus.deliver = deliver
                # Start shares the same request lifecycle with screen casting.
                call = bus.call_sync
                def call_sync(name, path, interface, action, *args):
                    return call(name, path, interface, 'OpenFile' if action == 'Start' else action, *args)
                bus.call_sync = call_sync
                with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
                     self.assertRaisesRegex(ValueError, 'timed out'):
                    picker.request_portal(bus, FakeGio, FakeGLib(bus), picker.CHOOSER, 1,
                                          method, '(ssa{sv})', ('', 'Test'), {}, picker.selected_uri)
                self.assertIsNone(bus.callback)
                self.assertIsNone(bus.owner_callback)
                self.assertNotIn('Close', [c[3] for c in bus.calls])

    def test_deadline_includes_submission_and_final_owner_check(self):
        for phase in ('OpenFile', 'final-owner'):
            with self.subTest(phase=phase):
                bus = FakeBus()
                bus.immediate = True
                now = [100.0]
                call = bus.call_sync
                def call_sync(name, path, interface, method, *args):
                    result = call(name, path, interface, method, *args)
                    if (phase == method or (phase == 'final-owner' and method == 'GetNameOwner'
                                             and bus.owner_reads == 3)):
                        now[0] = 190.0
                    return result
                bus.call_sync = call_sync
                with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
                     self.assertRaisesRegex(ValueError, 'timed out'):
                    self.request(bus)

    def test_periodic_check_waits_then_expires_without_input(self):
        bus = FakeBus(None)
        now = [100.0]
        glib = FakeGLib(bus)
        registered = []
        original = glib.timeout_add
        def add(delay, callback):
            registered.append(delay)
            return original(delay, callback)
        glib.timeout_add = add
        def run():
            now[0] = 101.0
            self.assertTrue(bus.timer())
            self.assertFalse(bus.quit_called)
            now[0] = 200.0
            self.assertTrue(bus.timer())
            self.assertTrue(bus.quit_called)
        loop = Loop(bus)
        loop.run = run
        glib.MainLoop = lambda: loop
        with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
             patch.object(glib, 'source_remove', wraps=glib.source_remove) as remove, \
             self.assertRaisesRegex(ValueError, 'timed out'):
            picker.request_file(bus, FakeGio, glib, 'palette')
        self.assertEqual(registered, [1000])
        remove.assert_called_once_with(13)
        self.assertEqual(bus.calls[-1][3], 'Close')

    def test_cancel_poll_still_wins_before_response(self):
        bus = FakeBus(None)
        glib = FakeGLib(bus)
        cancelled = [False]
        loop = Loop(bus)
        def run():
            cancelled[0] = True
            bus.timer()
            self.assertTrue(bus.quit_called)
        loop.run = run
        glib.MainLoop = lambda: loop
        with patch.object(glib, 'timeout_add', wraps=glib.timeout_add) as add, \
             self.assertRaises(picker.PortalCancelled):
            picker.request_portal(bus, FakeGio, glib, picker.SCREENSHOT, 2, 'Screenshot', '(sa{sv})',
                                  ('',), {}, lambda response: response, lambda: cancelled[0])
        self.assertEqual([call.args[0] for call in add.call_args_list], [100])
        self.assertEqual(bus.calls[-1][3], 'Close')

    def test_observed_owner_loss_after_response_is_irreversible(self):
        bus = FakeBus()
        original = bus.deliver
        def deliver():
            original()
            bus.change_owner(':1.7', ':1.8')
            bus.change_owner(':1.8', ':1.7')
        bus.deliver = deliver
        with self.assertRaisesRegex(ValueError, 'Portal service changed'):
            self.request(bus)
        self.assertIsNone(bus.callback)
        self.assertIsNone(bus.owner_callback)

    def test_uri_does_not_silently_discard_delimiters_or_prefix_spaces(self):
        for uri in (' file:///tmp/a.png', 'file:///tmp/a.png?', 'file:///tmp/a.png#'):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                picker.selected_uri((0, {'uris': [uri]}))
        self.assertEqual(picker.selected_uri((0, {'uris': ['file:///tmp/a%3F%23.png']})),
                         Path('/tmp/a?#.png'))

    def test_invalid_local_paths_and_unknown_kind(self):
        for value in ('relative.png', '/tmp/a\nb', '/tmp/a\x00b', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                picker.local_selection(value)
        with patch.object(picker, 'portal_select') as portal, self.assertRaises(ValueError):
            picker.pick_image('unknown')
        portal.assert_not_called()

    def test_malformed_discovery_never_queries_unpinned_owner(self):
        for reply in (None, ':1.7', (), ('org.example.Other',), (123,)):
            with self.subTest(reply=reply):
                bus = FakeBus()
                original = bus.call_sync

                def call(*args):
                    result = original(*args)
                    return Variant('(s)', reply) if args[3] == 'GetNameOwner' else result

                bus.call_sync = call
                with self.assertRaises(picker.PortalUnavailable):
                    self.request(bus)
                self.assertEqual([c[3] for c in bus.calls], ['GetNameOwner'])
                self.assertIsNone(bus.callback)

    def test_malformed_version_is_discovery_failure(self):
        for reply in (None, (), (4, 5), (True,), ('4',)):
            with self.subTest(reply=reply):
                bus = FakeBus()
                original = bus.call_sync

                def call(*args):
                    result = original(*args)
                    return Variant('(v)', reply) if args[3] == 'Get' else result

                bus.call_sync = call
                with self.assertRaises(picker.PortalUnavailable):
                    self.request(bus)
                self.assertEqual([c[3] for c in bus.calls], ['GetNameOwner', 'Get'])

    def test_malformed_terminal_signal_closes_only_own_request_without_fallback(self):
        for payload in (None, (), 7, (0,), (0, [], None), (0, []), (True, {}), (9, {})):
            for immediate in (True, False):
                with self.subTest(payload=payload, immediate=immediate):
                    bus = FakeBus((0, {}))
                    bus.immediate = immediate
                    original = bus.deliver

                    def deliver():
                        bus.response = payload
                        original()
                        # Even a queued valid reply cannot undo a malformed terminal signal.
                        bus.response = (0, {'uris': ['file:///tmp/late.png']})
                        original()

                    bus.deliver = deliver
                    with patch.object(picker, 'portal_select', side_effect=lambda kind: self.request(bus)), \
                            patch.object(picker.subprocess, 'run') as fallback, \
                            self.assertRaisesRegex(ValueError, 'Invalid portal response'):
                        picker.pick_image('palette')
                    fallback.assert_not_called()
                    self.assertTrue(bus.quit_called)
                    self.assertIsNone(bus.callback)
                    self.assertIsNone(bus.owner_callback)
                    self.assertEqual(bus.calls[-1][:4], (':1.7', bus.path, picker.REQUEST, 'Close'))

    def test_unpack_error_in_signal_is_terminal_but_foreign_signal_is_ignored(self):
        class BrokenVariant:
            def unpack(self):
                raise TypeError('unsupported response')

        for foreign in (True, False):
            with self.subTest(foreign=foreign):
                bus = FakeBus()
                original = bus.deliver

                def deliver():
                    bus.callback(bus, ':1.99' if foreign else ':1.7', bus.path,
                                 picker.REQUEST, 'Response', BrokenVariant(), None)
                    original()

                bus.deliver = deliver
                if foreign:
                    self.assertEqual(self.request(bus), Path('/tmp/my photo.png'))
                else:
                    with self.assertRaisesRegex(ValueError, 'Invalid portal response'):
                        self.request(bus)
                    self.assertEqual(bus.calls[-1][3], 'Close')
                self.assertIsNone(bus.callback)
                self.assertIsNone(bus.owner_callback)

    def test_malformed_owner_signal_cannot_allow_queued_selection(self):
        for payload in (None, (), (picker.PORTAL, ':1.7', 8)):
            with self.subTest(payload=payload):
                bus = FakeBus()
                original = bus.deliver

                def deliver():
                    bus.owner_callback(bus, picker.BUS, picker.BUS_PATH, picker.BUS,
                                       'NameOwnerChanged', Variant('(sss)', payload), None)
                    original()

                bus.deliver = deliver
                with self.assertRaisesRegex(ValueError, 'Portal service changed'):
                    self.request(bus)
                self.assertTrue(bus.quit_called)
                self.assertEqual(bus.calls[-1][3], 'Close')
                self.assertIsNone(bus.callback)
                self.assertIsNone(bus.owner_callback)

    def test_malformed_handle_after_submission_never_falls_back(self):
        for reply in (None, (), 'not-a-tuple', (123,)):
            with self.subTest(reply=reply):
                bus = FakeBus(None)
                original = bus.call_sync

                def call(*args):
                    result = original(*args)
                    return Variant('(o)', reply) if args[3] == 'OpenFile' else result

                bus.call_sync = call
                with patch.object(picker, 'portal_select', side_effect=lambda kind: self.request(bus)), \
                        patch.object(picker.subprocess, 'run') as fallback, self.assertRaises(ValueError):
                    picker.pick_image('palette')
                fallback.assert_not_called()
                self.assertEqual(bus.calls[-1][3], 'Close')
                self.assertIsNone(bus.callback)
                self.assertIsNone(bus.owner_callback)

    def test_malformed_final_owner_reply_rejects_completed_response_without_close(self):
        bus = FakeBus()
        original = bus.call_sync

        def call(*args):
            reply = original(*args)
            if args[3] == 'GetNameOwner' and bus.owner_reads == 3:
                return Variant('(s)', None)
            return reply

        bus.call_sync = call
        with self.assertRaises(ValueError):
            self.request(bus)
        self.assertEqual(bus.calls[-1][3], 'GetNameOwner')
        self.assertIsNone(bus.callback)
        self.assertIsNone(bus.owner_callback)

    def test_close_unpack_failure_does_not_mask_terminal_error(self):
        class BrokenVariant:
            def unpack(self):
                raise NotImplementedError('unsupported Close reply')

        bus = FakeBus((9, {}))
        original = bus.call_sync

        def call(*args):
            reply = original(*args)
            return BrokenVariant() if args[3] == 'Close' else reply

        bus.call_sync = call
        with self.assertRaisesRegex(ValueError, 'Invalid portal response'):
            self.request(bus)
        self.assertEqual(bus.calls[-1][:4], (':1.7', bus.path, picker.REQUEST, 'Close'))
        self.assertIsNone(bus.callback)
        self.assertIsNone(bus.owner_callback)

    def test_direct_parsers_reject_malformed_shape_with_value_error(self):
        for parse in (picker.selected_uri,):
            for payload in (None, 3, (), (0,), (True, {}), (0, [])):
                with self.subTest(parse=parse.__name__, payload=payload), self.assertRaises(ValueError):
                    parse(payload)


class PortalAdmissionBoundaryTests(unittest.TestCase):
    def request(self, bus, glib, parse, cancelled):
        return picker.request_portal(bus, FakeGio, glib, picker.CHOOSER, 1,
                                     'OpenFile', '(ssa{sv})', ('', 'Test'), {}, parse, cancelled)

    def test_retirement_during_variant_preparation_never_dispatches(self):
        for reason in ('cancel', 'deadline', 'owner'):
            with self.subTest(reason=reason):
                bus = FakeBus()
                glib = FakeGLib(bus)
                now = [100.0]
                cancelled = [False]

                def reply_type(signature):
                    if signature == '(o)':
                        if reason == 'cancel':
                            cancelled[0] = True
                        elif reason == 'deadline':
                            now[0] += picker.REQUEST_TIMEOUT
                        else:
                            bus.change_owner(':1.7', ':1.8')
                    return Variant(signature)

                glib.VariantType = reply_type
                error = {'cancel': picker.PortalCancelled, 'deadline': ValueError,
                         'owner': ValueError}[reason]
                with patch.object(picker.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                        self.assertRaises(error):
                    self.request(bus, glib, picker.selected_uri, lambda: cancelled[0])
                self.assertEqual([call[3] for call in bus.calls], ['GetNameOwner', 'Get', 'GetNameOwner'])
                self.assertIsNone(bus.callback)
                self.assertIsNone(bus.owner_callback)

    def test_result_retired_during_parser_never_returns_selection(self):
        for immediate in (False, True):
            for reason in ('cancel', 'deadline', 'owner', 'queued-owner'):
                with self.subTest(immediate=immediate, reason=reason):
                    bus = FakeBus()
                    bus.immediate = immediate
                    glib = FakeGLib(bus)
                    now = [100.0]
                    cancelled = [False]

                    def parse(response):
                        result = picker.selected_uri(response)
                        if reason == 'cancel':
                            cancelled[0] = True
                        elif reason == 'deadline':
                            now[0] += picker.REQUEST_TIMEOUT
                        elif reason == 'owner':
                            bus.change_owner(':1.7', ':1.8')
                        else:
                            # The signal has not been dispatched to the loop.
                            bus.owner_after_probe = ':1.8'
                        return result

                    with patch.object(picker.time, 'clock_gettime', side_effect=lambda _: now[0]), \
                            self.assertRaises(picker.PortalCancelled if reason == 'cancel' else ValueError):
                        self.request(bus, glib, parse, lambda: cancelled[0])
                    methods = [call[3] for call in bus.calls]
                    self.assertEqual(methods.count('OpenFile'), 1)
                    self.assertNotIn('Close', methods)  # Completed request, not an open dialog.
                    self.assertIsNone(bus.callback)
                    self.assertIsNone(bus.owner_callback)

    def test_success_retains_single_final_owner_query(self):
        for immediate in (False, True):
            with self.subTest(immediate=immediate):
                bus = FakeBus()
                bus.immediate = immediate
                result = self.request(bus, FakeGLib(bus), picker.selected_uri, lambda: False)
                self.assertEqual(result, Path('/tmp/my photo.png'))
                self.assertEqual([call[3] for call in bus.calls],
                                 ['GetNameOwner', 'Get', 'GetNameOwner', 'OpenFile', 'GetNameOwner'])
                self.assertIsNone(bus.callback)
                self.assertIsNone(bus.owner_callback)


if __name__ == '__main__':
    unittest.main()
