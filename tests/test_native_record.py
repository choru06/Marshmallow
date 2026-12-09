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

    def exchange(self, response, *, stopped=lambda: False, aborted=lambda: False, close_parent=False):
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
            with client:
                result = native.proxy(client, read, stopped, aborted, lambda phase, **kw: events.append((phase, kw)))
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

    def test_parent_disconnect_or_abort_never_sends_request(self):
        with self.assertRaises(ValueError):
            self.exchange(None, close_parent=True)
        with self.assertRaises(ValueError):
            self.exchange(None, aborted=lambda: True)


BATCH = ("selecting\nconnecting\nrecording\nstopping\nsaved\t" + PATH + "\n").encode()


class NativeRecordDeadlineTests(unittest.TestCase):
    def exercise(self, mode):
        read, write = os.pipe()
        now = [100.0]
        events = []
        real_select = native.select.select
        client, server = socket.socketpair()
        try:
            with client, server:
                client.settimeout(1)
                server.settimeout(1)
                server.sendall(BATCH)
                def select_ready(readers, writers, errors, timeout):
                    ready = real_select(readers, writers, errors, timeout)
                    if mode == "suspend-before-read" and client in readers:
                        now[0] = 205.0
                    return ready
                def emit(phase, **_):
                    events.append(phase)
                    if phase == "selecting":
                        if mode == "suspend-in-batch":
                            now[0] = 205.0
                        elif mode == "parent-in-batch":
                            os.write(write, b"x")
                def abort():
                    return mode == "abort-in-batch" and bool(events)
                with patch.object(native.time, "clock_gettime", side_effect=lambda _: now[0]), \
                     patch.object(native.select, "select", side_effect=select_ready):
                    if mode == "normal":
                        self.assertEqual(native.proxy(client, read, lambda: False, abort, emit), 0)
                    else:
                        reason = "Recording timed out" if mode.startswith("suspend") else "Shell disconnected"
                        with self.assertRaisesRegex(ValueError, reason):
                            native.proxy(client, read, lambda: False, abort, emit)
                self.assertEqual(server.recv(1), b"R")
                self.assertEqual(events, ["selecting", "connecting", "recording", "stopping", "saved"] if mode == "normal"
                                 else [] if mode == "suspend-before-read" else ["selecting"])
        finally:
            os.close(read)
            os.close(write)

    def test_elapsed_deadline_includes_suspend_and_covers_ready_read(self):
        self.exercise("suspend-before-read")

    def test_elapsed_deadline_rechecked_for_every_buffered_event(self):
        self.exercise("suspend-in-batch")

    def test_parent_or_abort_retires_remaining_buffered_events(self):
        for mode in ("parent-in-batch", "abort-in-batch"):
            with self.subTest(mode=mode):
                self.exercise(mode)

    def test_normal_complete_batch(self):
        self.exercise("normal")


if __name__ == "__main__":
    unittest.main()
