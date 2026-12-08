# SPDX-License-Identifier: MIT
"""Exercise manager retirement without a real desktop, using fragmented wire input."""
import runpy
import struct
import unittest
from pathlib import Path

BLUR = runpy.run_path(str(Path(__file__).resolve().parents[1] / "companion-shell/blur-capability.py"))
UINT = struct.Struct("=I")
HEADER = struct.Struct("=II")
PROTOCOL = BLUR["PROTOCOL"]


def message(sender, opcode, payload=b""):
    return HEADER.pack(sender, ((8 + len(payload)) << 16) | opcode) + payload


def advertise(name, interface=PROTOCOL):
    padded = interface.ljust((len(interface) + 3) & ~3, b"\0")
    return message(2, 0, HEADER.pack(name, len(interface)) + padded + UINT.pack(1))


def remove(name):
    return message(2, 1, UINT.pack(name))


def delete_id(object_id):
    return message(1, 1, UINT.pack(object_id))


def capability(object_id, flags=1):
    return message(object_id, 0, UINT.pack(flags))


SYNC = message(3, 0, UINT.pack(1)) + delete_id(3)


class Connection:
    def __init__(self, data):
        self.chunks = iter(data[i:i + 13] for i in range(0, len(data), 13))
        self.requests = []

    def settimeout(self, timeout):
        pass

    def recv(self, size):
        return next(self.chunks, b"")

    def sendall(self, data):
        self.requests.append(data)

    def manager_ids(self):
        return [UINT.unpack_from(data, len(data) - 4)[0] for data in self.requests
                if HEADER.unpack_from(data)[0] == 2]


class BlurLifecycle(unittest.TestCase):
    def test_acknowledged_id_reused_for_long_running_churn(self):
        rounds = 1000
        data = SYNC + b"".join(advertise(i) + capability(4) + remove(i) + delete_id(4)
                                for i in range(1, rounds + 1))
        connection = Connection(data)
        emitted = []
        BLUR["watch_connection"](connection, emitted.append)
        self.assertTrue(connection.manager_ids() == [4] * rounds)
        self.assertTrue(emitted == [0] + [1, 0] * rounds)

    def test_late_events_do_not_authorize_replacement_before_ack(self):
        data = (SYNC + advertise(10) + advertise(11) + capability(4) + remove(10)
                + capability(4) + delete_id(4) + capability(5) + remove(11)
                + delete_id(5) + advertise(12) + capability(5))
        connection = Connection(data)
        emitted = []
        BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(connection.manager_ids(), [4, 5, 5])
        self.assertEqual(emitted, [0, 1, 0, 1, 0, 1, 0])

    def test_invalid_display_and_manager_events_clear_capability(self):
        for event in (delete_id(4), delete_id(99), delete_id(3), message(1, 1),
                      message(4, 9), message(2, 9), capability(99)):
            with self.subTest(event=event):
                connection = Connection(SYNC + advertise(10) + capability(4) + event)
                emitted = []
                with self.assertRaises(ValueError):
                    BLUR["watch_connection"](connection, emitted.append)
                self.assertEqual(emitted, [0, 1, 0])

    def test_unacknowledged_churn_has_bounded_object_budget(self):
        limit = 64
        data = SYNC + b"".join(advertise(i + 1) + capability(i + 4) + remove(i + 1)
                                for i in range(limit + 1))
        connection = Connection(data)
        emitted = []
        with self.assertRaises(ValueError):
            BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(connection.manager_ids(), list(range(4, limit + 4)))
        self.assertEqual(emitted, [0] + [1, 0] * limit)

    def test_embedded_nul_interface_rejected(self):
        connection = Connection(SYNC + advertise(1) + capability(4) + advertise(2, b"bad\0name\0"))
        emitted = []
        with self.assertRaises(ValueError):
            BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(emitted, [0, 1, 0])

    def test_sync_id_never_reused_or_deleted_before_done(self):
        connection = Connection(delete_id(3))
        with self.assertRaises(ValueError):
            BLUR["watch_connection"](connection, lambda _: None)
        connection = Connection(SYNC + advertise(10) + capability(4))
        BLUR["watch_connection"](connection, lambda _: None)
        self.assertEqual(connection.manager_ids(), [4])


if __name__ == "__main__":
    unittest.main()
