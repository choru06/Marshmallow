# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion-shell"))
import native_record as native

PATH = "/home/user/Videos/Recordings/marshmallow-native-1760000000-123456789-12-0.webm"


class NativeRecordTests(unittest.TestCase):
    def test_socket_is_private_and_display_scoped(self):
        with tempfile.TemporaryDirectory() as root, socket.socket(socket.AF_UNIX) as server:
            path = Path(root) / "marshmallow-record-wayland-2.sock"
            server.bind(str(path))
            path.chmod(0o600)
            self.assertEqual(native.socket_path(root, "wayland-2"), path)
            for name in ("../wayland-2", "/tmp/socket", "", ".", "a/b"):
                with self.assertRaises(ValueError):
                    native.socket_path(root, name)
            path.chmod(0o666)
            with self.assertRaises(ValueError):
                native.socket_path(root, "wayland-2")

    def exchange(self, response, *, stopped=lambda: False, aborted=lambda: False, close_parent=False,
                 on_event=lambda phase: None, on_recv=lambda: None, on_timeout=lambda value: None):
        read, write = os.pipe()
        client, server = socket.socketpair()
        events, commands = [], []
        client.settimeout(2)
        server.settimeout(2)
        def serve():
            with server:
                try:
                    commands.append(server.recv(1))
                    if response is not None:
                        for chunk in response:
                            server.sendall(chunk)
                    if stopped():
                        commands.append(server.recv(1))
                        server.sendall(b"cancelled\n")
                except OSError:
                    pass
        thread = threading.Thread(target=serve)
        thread.start()
        try:
            if close_parent:
                os.close(write)
                write = None
            class ObservedPeer:
                def fileno(self):
                    return client.fileno()
                def settimeout(self, value):
                    client.settimeout(value)
                    on_timeout(value)
                def sendall(self, data):
                    client.sendall(data)
                def recv(self, size):
                    data = client.recv(size)
                    on_recv()
                    return data
            def emit(phase, **kw):
                events.append((phase, kw))
                on_event(phase)
            with client:
                result = native.proxy(ObservedPeer(), read, stopped, aborted, emit)
            return result, events, commands
        finally:
            os.close(read)
            if write is not None:
                os.close(write)
            thread.join(3)
            self.assertFalse(thread.is_alive())

    def test_split_events_and_saved_path(self):
        result, events, commands = self.exchange([b"select", b"ing\nconnecting\nrecording\nstopping\n", ("saved\t" + PATH + "\n").encode()])
        self.assertEqual(result, 0)
        self.assertEqual(commands, [b"R"])
        self.assertEqual([phase for phase, _ in events], ["selecting", "connecting", "recording", "stopping", "saved"])
        self.assertEqual(events[-1][1], {"path": PATH})

    def test_stop_requests_cancel_without_starting_another_session(self):
        result, events, commands = self.exchange([b"selecting\n"], stopped=lambda: True)
        self.assertEqual(result, 0)
        self.assertEqual(commands, [b"R", b"S"])
        self.assertEqual(events[-1], ("cancelled", {}))

    def test_unexpected_or_unbounded_events_fail_closed(self):
        for data in (b"recording\n", b"selecting\nselecting\n", b"selecting\nconnecting\nstopping\nsaved\t/tmp/invalid.webm\n", b"x" * (native.MAX_LINE + 1), b"selecting\n", b"\xff\n"):
            with self.subTest(data=data[:40]), self.assertRaises(ValueError):
                self.exchange([data])
        for value in (PATH.replace("/Videos/", "/../"), PATH.replace("Recordings", "Other"), PATH + "\n", "file://" + PATH):
            self.assertFalse(native.valid_path(value))

    def test_elapsed_deadline_is_rechecked_after_socket_read(self):
        now = [0.0]
        events = []
        with patch.object(native.time, 'monotonic', side_effect=lambda: now[0]), \
                patch.object(native.time, 'clock_gettime', side_effect=lambda clock: now[0]), \
                self.assertRaisesRegex(ValueError, 'Recording timed out'):
            self.exchange([b"selecting\n"], on_event=events.append,
                          on_recv=lambda: now.__setitem__(0, 105.0))
        self.assertEqual(events, [])

    def test_elapsed_deadline_rejects_saved_in_already_received_batch(self):
        now = [0.0]
        events = []
        def observe(phase):
            events.append(phase)
            if phase == "stopping":
                now[0] = 106.0
        data = ("selecting\nconnecting\nrecording\nstopping\nsaved\t" + PATH + "\n").encode()
        with patch.object(native.time, 'monotonic', side_effect=lambda: now[0]), \
                patch.object(native.time, 'clock_gettime', side_effect=lambda clock: now[0]) as clock, \
                self.assertRaisesRegex(ValueError, 'Recording timed out'):
            self.exchange([data], on_event=observe)
        self.assertEqual(events, ["selecting", "connecting", "recording", "stopping"])
        self.assertTrue(all(call.args == (native.time.CLOCK_BOOTTIME,) for call in clock.call_args_list))
        self.assertGreater(clock.call_count, 0)

    def test_socket_io_timeout_is_clamped_to_remaining_consent_budget(self):
        now = [0.0]
        limits = []
        def observe_timeout(value):
            limits.append(value)
            if len(limits) == 1:
                now[0] = 104.75
        with patch.object(native.time, 'clock_gettime', side_effect=lambda clock: now[0]):
            result, _, _ = self.exchange([b"cancelled\n"], on_timeout=observe_timeout)
        self.assertEqual(result, 0)
        self.assertEqual(limits, [2, 0.25])

    def test_abort_during_buffered_batch_retires_all_remaining_events(self):
        events = []
        with self.assertRaisesRegex(ValueError, 'Shell disconnected'):
            self.exchange([b"selecting\nconnecting\ncancelled\n"], on_event=events.append,
                          aborted=lambda: bool(events))
        self.assertEqual(events, ["selecting"])

    def test_parent_disconnect_or_abort_never_sends_request(self):
        with self.assertRaises(ValueError):
            self.exchange(None, close_parent=True)
        with self.assertRaises(ValueError):
            self.exchange(None, aborted=lambda: True)


if __name__ == "__main__":
    unittest.main()
