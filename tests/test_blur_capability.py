"""Exercise the Wayland watcher with local sockets, never the desktop."""
import importlib.util
from pathlib import Path
import socket
import subprocess
import sys
import os
import threading
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('blur', Path(__file__).resolve().parents[1] / 'companion-shell/blur-capability.py')
blur = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blur)


def message(sender, opcode, payload=b''):
    return blur.HEADER.pack(sender, ((8 + len(payload)) << 16) | opcode) + payload


def global_event(name, interface=blur.PROTOCOL, version=1):
    return message(2, 0, blur.HEADER.pack(name, len(interface)) + interface.ljust((len(interface)+3)&~3, b'\0') + blur.UINT.pack(version))


class BlurTests(unittest.TestCase):
    def test_capability_bit_zero_and_eof_clear_the_boolean_stream(self):
        for flags, expected in ((0, [0]), (1, [0, 1, 0]), (2, [0]),
                                (3, [0, 1, 0]), (0xfffffffe, [0])):
            with self.subTest(flags=flags):
                client, server = socket.socketpair()
                with client, server:
                    server.sendall(global_event(7) + message(3, 0, blur.UINT.pack(1))
                                   + message(4, 0, blur.UINT.pack(flags)))
                    server.shutdown(socket.SHUT_WR)
                    out = []
                    blur.watch_connection(client, out.append)
                    self.assertEqual(out, expected)

    def test_missing_manager_and_missing_capability_at_eof_stay_opaque(self):
        for packet in (message(3, 0, blur.UINT.pack(1)), global_event(7)):
            with self.subTest(packet=packet):
                client, server = socket.socketpair()
                with client, server:
                    server.sendall(packet)
                    server.shutdown(socket.SHUT_WR)
                    out = []
                    blur.watch_connection(client, out.append)
                    self.assertEqual(out, [0])

    def test_cli_closed_stdout_exits_without_traceback(self):
        env = dict(os.environ)
        env.pop("XDG_RUNTIME_DIR", None)
        env.pop("WAYLAND_DISPLAY", None)
        process = subprocess.Popen([sys.executable, "-B", spec.origin], env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(process.kill if process.poll() is None else lambda: None)
        process.stdout.close()
        with process.stderr:
            errors = process.stderr.read()
        self.assertEqual(process.wait(timeout=5), 0, errors.decode())
        self.assertEqual(errors, b"")

    def test_silent_registry_fails_within_deadline(self):
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(.6)  # safety limit for the old implementation
            out = []
            start = time.monotonic()
            with patch.object(blur, 'HANDSHAKE_TIMEOUT', .05, create=True):
                with self.assertRaises(TimeoutError):
                    blur.watch_connection(client, out.append)
            self.assertLess(time.monotonic() - start, .4)
            self.assertEqual(out, [0])

    def test_missing_capabilities_after_sync_expires(self):
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(.6)
            server.sendall(global_event(7) + message(3, 0, blur.UINT.pack(1)))
            out = []
            start = time.monotonic()
            with patch.object(blur, 'HANDSHAKE_TIMEOUT', .05, create=True):
                with self.assertRaises(TimeoutError):
                    blur.watch_connection(client, out.append)
            self.assertLess(time.monotonic() - start, .4)
            self.assertEqual(out, [0])

    def test_duplicate_registry_name_cannot_retain_blur(self):
        client, server = socket.socketpair()
        with client, server:
            server.sendall(global_event(7) + message(3, 0, blur.UINT.pack(1)) + message(4, 0, blur.UINT.pack(1)) + global_event(7, b'wl_output\0'))
            server.shutdown(socket.SHUT_WR)
            out = []
            with self.assertRaises(ValueError):
                blur.watch_connection(client, out.append)
            self.assertEqual(out, [0, 1, 0])

    def test_global_limit_bounds_live_registry(self):
        client, server = socket.socketpair()
        with client, server:
            server.sendall(b''.join(global_event(i, b'wl_output\0') for i in range(1, 5)))
            server.shutdown(socket.SHUT_WR)
            with patch.object(blur, 'MAX_GLOBALS', 3, create=True):
                with self.assertRaises(ValueError):
                    blur.watch_connection(client, lambda _: None)

    def test_fragmented_wire_handshake_and_rebind_ignore_retired_manager(self):
        client, server = socket.socketpair()
        with client, server:
            server.settimeout(1)
            out, errors = [], []
            def watch():
                try:
                    blur.watch_connection(client, out.append)
                except Exception as error:
                    errors.append(error)
            def exact(count):
                data = b''
                while len(data) < count:
                    chunk = server.recv(count - len(data))
                    if not chunk:
                        raise EOFError('watcher disconnected')
                    data += chunk
                return data
            def receive():
                sender, header = blur.HEADER.unpack(exact(8))
                return sender, header & 0xffff, exact((header >> 16) - 8)
            worker = threading.Thread(target=watch)
            worker.start()
            try:
                self.assertEqual(receive(), (1, 1, blur.UINT.pack(2)))
                self.assertEqual(receive(), (1, 0, blur.UINT.pack(3)))
                packet = global_event(7) + global_event(8) + message(3, 0, blur.UINT.pack(1))
                server.sendall(packet[:5])
                server.sendall(packet[5:])
                sender, opcode, payload = receive()
                self.assertEqual((sender, opcode), (2, 0))
                self.assertEqual(blur.HEADER.unpack_from(payload)[0], 7)
                self.assertEqual(blur.UINT.unpack(payload[-4:])[0], 4)
                server.sendall(message(4, 0, blur.UINT.pack(1)) + message(2, 1, blur.UINT.pack(7)))
                self.assertEqual(receive(), (4, 0, b''))
                sender, opcode, payload = receive()
                self.assertEqual((sender, opcode), (2, 0))
                self.assertEqual(blur.HEADER.unpack_from(payload)[0], 8)
                self.assertEqual(blur.UINT.unpack(payload[-4:])[0], 5)
                server.sendall(message(4, 0, blur.UINT.pack(1)) + message(5, 0, blur.UINT.pack(1)))
            finally:
                server.shutdown(socket.SHUT_WR)
                worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(out, [0, 1, 0, 1, 0])

    def test_idle_after_sync_does_not_poll_or_expire(self):
        client, server = socket.socketpair()
        with client, server:
            server.sendall(message(3, 0, blur.UINT.pack(1)))
            out, errors = [], []
            def watch():
                try:
                    blur.watch_connection(client, out.append)
                except Exception as error:
                    errors.append(error)
            with patch.object(blur, 'HANDSHAKE_TIMEOUT', .05, create=True):
                worker = threading.Thread(target=watch)
                worker.start()
                try:
                    time.sleep(.15)
                    self.assertTrue(worker.is_alive())
                    server.sendall(global_event(7) + message(4, 0, blur.UINT.pack(1)) + message(2, 1, blur.UINT.pack(7)))
                finally:
                    server.shutdown(socket.SHUT_WR)
                    worker.join(1)
                self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(out, [0, 1, 0])


class BlurElapsedDeadlineTests(unittest.TestCase):
    def test_late_registry_or_capability_packet_never_enables_blur(self):
        for phase in ('registry', 'capability'):
            with self.subTest(phase=phase):
                now = [time.monotonic()]
                events = []
                client, server = socket.socketpair()
                with client, server:
                    server.sendall(global_event(7) + message(3, 0, blur.UINT.pack(1))
                                   + (message(4, 0, blur.UINT.pack(1)) if phase == 'registry' else b''))
                    class Peer:
                        def settimeout(self, value):
                            client.settimeout(value)

                        def sendall(self, data):
                            client.sendall(data)
                            if phase == 'capability' and blur.HEADER.unpack_from(data)[0] == 2:
                                server.sendall(message(4, 0, blur.UINT.pack(1)))
                                server.shutdown(socket.SHUT_WR)

                        def recv(self, size):
                            data = client.recv(size)
                            if phase == 'registry' or data == message(4, 0, blur.UINT.pack(1)):
                                now[0] += blur.HANDSHAKE_TIMEOUT + 1
                                if phase == 'registry':
                                    server.shutdown(socket.SHUT_WR)
                            return data

                    with patch.object(blur.time, 'clock_gettime', side_effect=lambda _: now[0]):
                        with self.assertRaises(TimeoutError):
                            blur.watch_connection(Peer(), events.append)
                self.assertEqual(events, [0])

    def test_silent_handshake_rechecks_boottime_after_short_wait(self):
        now = [time.monotonic()]
        waits = []
        client, server = socket.socketpair()
        with client, server:
            class Peer:
                def settimeout(self, value):
                    client.settimeout(value)

                def sendall(self, data):
                    client.sendall(data)

                def recv(self, size):
                    waits.append(client.gettimeout())
                    try:
                        return client.recv(size)
                    except TimeoutError:
                        now[0] += blur.HANDSHAKE_TIMEOUT + 1
                        raise

            with patch.object(blur.time, 'clock_gettime', side_effect=lambda _: now[0]):
                with self.assertRaises(TimeoutError):
                    blur.watch_connection(Peer(), lambda _: None)
        self.assertEqual(len(waits), 1)
        self.assertLessEqual(waits[0], .25)

    def test_settled_connection_remains_blocking_without_periodic_poll(self):
        now = [time.monotonic()]
        waits, events = [], []
        client, server = socket.socketpair()
        with client, server:
            server.sendall(message(3, 0, blur.UINT.pack(1)))
            server.shutdown(socket.SHUT_WR)
            class Peer:
                def settimeout(self, value):
                    client.settimeout(value)

                def sendall(self, data):
                    client.sendall(data)

                def recv(self, size):
                    waits.append(client.gettimeout())
                    return client.recv(size)

            with patch.object(blur.time, 'clock_gettime', side_effect=lambda _: now[0]):
                blur.watch_connection(Peer(), events.append)
        self.assertIsNone(waits[-1])
        self.assertEqual(events, [0])


if __name__ == '__main__':
    unittest.main()
