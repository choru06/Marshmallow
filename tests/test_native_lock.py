# SPDX-License-Identifier: MIT
"""Marshmallow lock helpers without a compositor, PAM, logind or a real sleep."""
import importlib.util
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bridge = load('bridge_native_lock', 'companion-shell/bridge.py')
capability = load('lock_capability', 'companion-shell/standalone/lock_capability.py')


def message(sender, opcode, payload=b''):
    return struct.pack('=II', sender, ((8 + len(payload)) << 16) | opcode) + payload


def global_event(name, interface, version=1):
    data = interface + b'\0'
    padded = data.ljust((len(data) + 3) & ~3, b'\0')
    return message(2, 0, struct.pack('=II', name, len(data)) + padded + struct.pack('=I', version))


class FakeWayland:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = []

    def settimeout(self, timeout):
        pass

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, _size):
        return self.chunks.pop(0) if self.chunks else b''


class CapabilityProbeTests(unittest.TestCase):
    def test_registry_lists_session_lock_before_sync(self):
        done = message(3, 0, struct.pack('=I', 1))
        data = global_event(1, b'wl_compositor') + global_event(7, b'ext_session_lock_manager_v1') + done
        # Split at arbitrary boundaries: messages are reassembled.
        connection = FakeWayland([data[i:i + 5] for i in range(0, len(data), 5)])
        self.assertTrue(capability.session_lock_advertised(connection))
        self.assertEqual(len(connection.sent), 2, 'only get_registry and sync; nothing is bound')

    def test_missing_protocol_error_or_disconnect_is_unavailable(self):
        done = message(3, 0, struct.pack('=I', 1))
        self.assertFalse(capability.session_lock_advertised(FakeWayland([global_event(1, b'wl_shm') + done])))
        # A global after the sync callback does not count.
        late = FakeWayland([done + global_event(7, b'ext_session_lock_manager_v1')])
        self.assertFalse(capability.session_lock_advertised(late))
        with self.assertRaises(ValueError):
            capability.session_lock_advertised(FakeWayland([message(1, 0, b'\0' * 12)]))
        with self.assertRaises(ValueError):
            capability.session_lock_advertised(FakeWayland([global_event(7, b'ext_session_lock_manager_v1')]))
        with patch.dict(os.environ, {'WAYLAND_DISPLAY': ''}, clear=True):
            self.assertFalse(capability.wayland_session_lock())

    def test_registry_removals_are_applied_before_sync(self):
        done = message(3, 0, struct.pack('=I', 1))
        first = global_event(7, b'ext_session_lock_manager_v1')
        second = global_event(8, b'ext_session_lock_manager_v1')
        remove = message(2, 1, struct.pack('=I', 7))
        for events, expected in ((first + remove, False),
                                 (first + second + remove, True),
                                 (first + remove + second, True),
                                 (first + message(2, 1, struct.pack('=I', 9)), True)):
            with self.subTest(expected=expected, events=events):
                data = events + done
                self.assertEqual(capability.session_lock_advertised(
                    FakeWayland([data[i:i + 7] for i in range(0, len(data), 7)])), expected)

    def test_malformed_registry_or_sync_does_not_confirm_support(self):
        first = global_event(7, b'ext_session_lock_manager_v1')
        done = message(3, 0, struct.pack('=I', 1))
        for data in (first + message(2, 1) + done,
                     first + message(3, 0),
                     global_event(7, b'ext_session_lock_manager_v1', version=0) + done):
            with self.subTest(data=data), self.assertRaises(ValueError):
                capability.session_lock_advertised(FakeWayland([data]))

    def test_streaming_data_cannot_extend_total_probe_deadline(self):
        stamp = 100.0
        first = global_event(7, b'ext_session_lock_manager_v1')
        done = message(3, 0, struct.pack('=I', 1))

        class SlowWayland(FakeWayland):
            def recv(self, size):
                nonlocal stamp
                stamp += 0.6
                return super().recv(size)

        connection = SlowWayland([first, global_event(1, b'wl_shm'),
                                  global_event(2, b'wl_compositor'), done])
        with patch.object(capability, 'probe_clock', side_effect=lambda: stamp), self.assertRaises(TimeoutError):
            capability.session_lock_advertised(connection)
        self.assertEqual(len(connection.sent), 2)

    def test_duplicate_live_registry_name_is_rejected(self):
        lock = global_event(7, b'ext_session_lock_manager_v1')
        other = global_event(7, b'wl_shm')
        done = message(3, 0, struct.pack('=I', 1))
        for events in (lock + other, other + lock, lock + lock, other + other +
                       global_event(8, b'ext_session_lock_manager_v1')):
            with self.subTest(events=events), self.assertRaisesRegex(ValueError, 'Duplicate registry global'):
                capability.session_lock_advertised(FakeWayland([events + done]))
        # Reuse after explicit removal is not ambiguous.
        remove = message(2, 1, struct.pack('=I', 7))
        self.assertFalse(capability.session_lock_advertised(FakeWayland([lock + remove + other + done])))
        self.assertTrue(capability.session_lock_advertised(FakeWayland([other + remove + lock + done])))

    def test_unexpected_events_cannot_confirm_lock_support(self):
        lock = global_event(7, b'ext_session_lock_manager_v1')
        done = message(3, 0, struct.pack('=I', 1))
        for invalid in (message(2, 9), message(3, 1), message(99, 0),
                        message(1, 1, struct.pack('=I', 2)), message(1, 1)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                capability.session_lock_advertised(FakeWayland([lock + invalid + done]))

    def test_registry_parser_keeps_partial_frame_after_dense_batch(self):
        lock = global_event(7, b'ext_session_lock_manager_v1')
        done = message(3, 0, struct.pack('=I', 1))
        batch = b''.join(global_event(i, b'wl_shm') for i in range(100, 1100))
        for split in range(1, len(done)):
            self.assertTrue(capability.session_lock_advertised(
                FakeWayland([lock + batch + done[:split], done[split:]])))

    def test_registry_interface_cannot_contain_embedded_nul(self):
        done = message(3, 0, struct.pack('=I', 1))
        lock = global_event(7, b'ext_session_lock_manager_v1')
        bad = global_event(8, b'wl_shm\0unexpected')
        with self.assertRaisesRegex(ValueError, 'Malformed registry interface'):
            capability.session_lock_advertised(FakeWayland([lock + bad + done]))

    def test_total_registry_work_is_bounded_even_with_constant_clock(self):
        first = global_event(7, b'ext_session_lock_manager_v1')
        remove = message(2, 1, struct.pack('=I', 9))
        done = message(3, 0, struct.pack('=I', 1))
        with patch.object(capability, 'MAX_MESSAGES', 4, create=True), patch.object(capability, 'probe_clock', return_value=100):
            self.assertTrue(capability.session_lock_advertised(FakeWayland([first + remove * 2 + done])))
            for chunks in ([first + remove * 3 + done], [first, remove, remove, remove, done]):
                with self.subTest(chunks=chunks), self.assertRaisesRegex(ValueError, 'message limit'):
                    capability.session_lock_advertised(FakeWayland(chunks))

    def test_registry_exact_byte_limit_and_read_ahead(self):
        lock = global_event(7, capability.PROTOCOL)
        done = message(3, 0, struct.pack('=I', 1))
        raw = lock + done
        with patch.object(capability, 'MAX_REGISTRY_BYTES', len(raw)):
            self.assertTrue(capability.session_lock_advertised(
                FakeWayland([raw + global_event(8, b'wl_shm')])))
            self.assertTrue(capability.session_lock_advertised(
                FakeWayland([raw[i:i+5] for i in range(0, len(raw), 5)])))
        with patch.object(capability, 'MAX_REGISTRY_BYTES', len(raw)-1), \
             self.assertRaisesRegex(ValueError, 'byte limit'):
            capability.session_lock_advertised(FakeWayland([raw]))

    def test_registry_rejects_overlimit_header_before_body_read(self):
        lock = global_event(7, capability.PROTOCOL)
        other = global_event(8, b'x'*100)
        done = message(3, 0, struct.pack('=I', 1))
        connection = FakeWayland([lock+other[:8], other[8:]+done])
        with patch.object(capability, 'MAX_REGISTRY_BYTES', len(lock)+len(other)-1), \
             self.assertRaisesRegex(ValueError, 'byte limit'):
            capability.session_lock_advertised(connection)
        self.assertEqual(connection.chunks, [other[8:]+done])

    def test_registry_actual_socket_byte_budget(self):
        lock = global_event(7, capability.PROTOCOL)
        done = message(3, 0, struct.pack('=I', 1))
        oversized = lock+b''.join(global_event(i, b'x'*60000) for i in range(100, 140))+done
        for wire, valid in ((lock+done, True), (oversized, False)):
            with self.subTest(valid=valid):
                a, b = socket.socketpair()
                errors = []
                def peer():
                    try:
                        with b:
                            b.settimeout(2)
                            request = bytearray()
                            while len(request) < 24:
                                data = b.recv(24-len(request))
                                if not data:
                                    return
                                request.extend(data)
                            b.sendall(wire)
                    except (BrokenPipeError, ConnectionResetError) as error:
                        if valid:
                            errors.append(error)
                    except BaseException as error:
                        errors.append(error)
                worker = threading.Thread(target=peer)
                worker.start()
                try:
                    with a:
                        if valid:
                            self.assertTrue(capability.session_lock_advertised(a))
                        else:
                            with self.assertRaisesRegex(ValueError, 'byte limit'):
                                capability.session_lock_advertised(a)
                finally:
                    worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertEqual(errors, [])

    def test_expired_sync_processing_cannot_confirm_support(self):
        lock = global_event(7, b'ext_session_lock_manager_v1')
        done = message(3, 0, struct.pack('=I', 1))
        clock = [100.0]
        original = capability.messages

        def messages(*args):
            for sender, opcode, payload in original(*args):
                if sender == 3:
                    clock[0] = 103.0
                yield sender, opcode, payload

        with patch.object(capability, 'probe_clock', side_effect=lambda: clock[0]), patch.object(capability, 'messages', messages):
            with self.assertRaises(TimeoutError):
                capability.session_lock_advertised(FakeWayland([lock + done]))

    def test_pam_service_only_from_fixed_names(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(capability.pam_service(folder), '')
            Path(folder, 'sudo').write_text('auth include system-auth\n')
            self.assertEqual(capability.pam_service(folder), '')
            Path(folder, 'login').write_text('auth include system-local-login\n')
            self.assertEqual(capability.pam_service(folder), 'login')
            Path(folder, 'swaylock').mkdir()
            self.assertEqual(capability.pam_service(folder), 'login', 'a directory is not a PAM file')
            os.rmdir(Path(folder, 'swaylock'))
            Path(folder, 'swaylock').write_text('auth include login\n')
            self.assertEqual(capability.pam_service(folder), 'swaylock')

    def test_kwin_never_offers_the_native_lock(self):
        with patch.dict(os.environ, {'MARSHMALLOW_COMPOSITOR': 'kwin', 'WAYLAND_DISPLAY': 'wayland-0'}, clear=True), \
             patch.object(capability, 'wayland_session_lock', return_value=True) as probe, \
             patch('builtins.print') as printed:
            capability.main()
        probe.assert_not_called()
        self.assertIn('"sessionLock": false', printed.call_args.args[0])


class SuspendProbeTests(unittest.TestCase):
    def setUp(self):
        self.boot = 100.0
        clock = patch.object(capability.time, 'clock_gettime', side_effect=lambda clock: self.boottime(clock))
        mono = patch.object(capability.time, 'monotonic', return_value=100.0)
        clock.start()
        mono.start()
        self.addCleanup(clock.stop)
        self.addCleanup(mono.stop)
        self.lock = global_event(7, b'ext_session_lock_manager_v1')
        self.done = message(3, 0, struct.pack('=I', 1))

    def boottime(self, clock):
        self.assertEqual(clock, capability.time.CLOCK_BOOTTIME)
        return self.boot

    def test_resume_during_connect_cannot_issue_registry_requests(self):
        test = self
        class Connection(FakeWayland):
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def connect(self, _path): test.boot = 110.0
        connection = Connection([self.lock + self.done])
        with patch.dict(os.environ, {'WAYLAND_DISPLAY': '/fixture/wayland'}, clear=True), \
             patch.object(capability.socket, 'socket', return_value=connection):
            self.assertFalse(capability.wayland_session_lock())
        self.assertEqual(connection.sent, [])

    def test_resume_during_first_request_cannot_issue_sync(self):
        test = self
        class Connection(FakeWayland):
            def sendall(self, data):
                super().sendall(data)
                test.boot = 110.0
        connection = Connection([self.lock + self.done])
        with self.assertRaises(TimeoutError):
            capability.session_lock_advertised(connection)
        self.assertEqual(len(connection.sent), 1)

    def test_resume_during_receive_rejects_late_sync_and_partial_data(self):
        test = self
        class Connection(FakeWayland):
            def recv(self, size):
                chunk = super().recv(size)
                test.boot = 110.0
                return chunk
        for chunk in (self.lock + self.done, self.lock[:4], b''):
            with self.subTest(chunk=chunk):
                self.boot = 100.0
                connection = Connection([chunk, self.lock + self.done])
                with self.assertRaises(TimeoutError):
                    capability.session_lock_advertised(connection)
                self.assertEqual(len(connection.sent), 2)

    def test_sync_at_deadline_is_rejected_but_in_time_sync_is_valid(self):
        original = capability.messages
        for elapsed, expected in ((1.999, True), (2.0, False), (10.0, False)):
            with self.subTest(elapsed=elapsed):
                self.boot = 100.0
                def messages(*args):
                    for sender, opcode, payload in original(*args):
                        if sender == 3:
                            self.boot = 100.0 + elapsed
                        yield sender, opcode, payload
                with patch.object(capability, 'messages', messages):
                    connection = FakeWayland([self.lock + self.done])
                    if expected:
                        self.assertTrue(capability.session_lock_advertised(connection))
                    else:
                        with self.assertRaises(TimeoutError):
                            capability.session_lock_advertised(connection)


class NativeSuspendTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='mm-native-lock-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        environment = patch.dict(os.environ, {'MARSHMALLOW_STANDALONE': '1', 'MARSHMALLOW_COMPOSITOR': 'hyprland',
                                              'MARSHMALLOW_SESSION_CONTROL': str(self.root / 'control')}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.context = (':1.42', '/org/freedesktop/login1/session/_32')
        self.patch(bridge, 'managed_session_request', return_value=True)
        self.patch(bridge, 'suspend_context', return_value=self.context)
        self.power = self.patch(bridge, 'output')

    def patch(self, obj, name, *args, **kwargs):
        p = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_secure_lock_allows_one_suspend(self):
        states = self.patch(bridge, 'native_lock_state', return_value='secure')
        bridge.suspend_after_native_lock()
        self.power.assert_called_once()
        self.assertEqual(self.power.call_args.args[0][-3:], ['Suspend', 'b', 'false'])
        self.assertEqual(states.call_count, 2, 'checked before and right before Suspend')

    def test_unconfirmed_or_lost_lock_never_suspends(self):
        for answers in (['pending'], ['unlocked'], ['unavailable'], ['secure', 'unlocked'], ['secure', 'pending']):
            with self.subTest(answers=answers), patch.object(bridge, 'native_lock_state', side_effect=answers):
                with self.assertRaises(bridge.BridgeError):
                    bridge.suspend_after_native_lock()
        self.power.assert_not_called()

    def test_kwin_unmanaged_or_changed_session_never_suspends(self):
        self.patch(bridge, 'native_lock_state', return_value='secure')
        with patch.dict(os.environ, {'MARSHMALLOW_COMPOSITOR': 'kwin'}), self.assertRaises(bridge.BridgeError):
            bridge.suspend_after_native_lock()
        with patch.object(bridge, 'managed_session_request', return_value=False), self.assertRaises(bridge.BridgeError):
            bridge.suspend_after_native_lock()
        with patch.object(bridge, 'suspend_context', side_effect=[self.context, None]), self.assertRaises(bridge.BridgeError):
            bridge.suspend_after_native_lock()
        self.power.assert_not_called()

    def test_lock_state_reads_only_known_answers(self):
        def reply(stdout, code=0):
            return subprocess.CompletedProcess([], code, stdout=stdout, stderr='')
        for result, expected in ((reply('secure\n'), 'secure'), (reply('pending\n'), 'pending'),
                                 (reply('secure', 1), 'unavailable'), (reply('locked\n'), 'unavailable'),
                                 (subprocess.TimeoutExpired(['qs'], 3), 'unavailable'), (OSError(), 'unavailable')):
            with self.subTest(result=result), patch.object(bridge.subprocess, 'run',
                                                           **({'side_effect': result} if isinstance(result, Exception)
                                                              else {'return_value': result})) as run:
                self.assertEqual(bridge.native_lock_state(), expected)
                command = run.call_args.args[0]
                self.assertEqual(command[:2], ['qs', 'ipc'])
                self.assertEqual(command[-3:], ['call', 'marshmallow', 'lockState'])

    def test_session_command_dispatches_without_colors(self):
        call = self.patch(bridge, 'suspend_after_native_lock', return_value=None)
        bridge.main(['session', 'suspend-locked'])
        call.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
