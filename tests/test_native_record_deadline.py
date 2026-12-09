# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion-shell"))
import native_record as native

PATH = "/home/user/Videos/Recordings/marshmallow-native-1760000000-123456789-12-0.webm"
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
