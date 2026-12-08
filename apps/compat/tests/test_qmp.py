# SPDX-License-Identifier: MIT
import json
import socket
import threading
import unittest
import subprocess
import sys
from pathlib import Path

from apps.compat.qmp import QMPClient, QMPError, open_channel, monitor_options


class QMPTests(unittest.TestCase):
    def fixture(self, handler):
        client, listener = open_channel()
        self.addCleanup(client.close)
        self.addCleanup(listener.close)
        errors = []
        def server():
            try:
                with listener.accept()[0] as peer, peer.makefile("rb") as stream:
                    peer.settimeout(2)
                    peer.sendall(b'{"QMP":{"version":{},"capabilities":[]}}\r\n')
                    def receive():
                        return json.loads(stream.readline())
                    def reply(request, value):
                        peer.sendall(json.dumps({"return": value, "id": request["id"]}).encode() + b"\r\n")
                    hello = receive()
                    self.assertEqual(hello["execute"], "qmp_capabilities")
                    reply(hello, {})
                    handler(peer, receive, reply)
            except BaseException as exc:
                errors.append(exc)
        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        def finish():
            client.close()
            thread.join(3)
            self.assertFalse(thread.is_alive())
            if errors:
                raise errors[0]
        self.addCleanup(finish)
        return QMPClient(client, timeout=0.5)

    def test_only_inherited_unix_listener_and_fixed_monitor(self):
        client, listener = open_channel()
        with client, listener:
            self.assertFalse(Path(listener.getsockname()).exists())
            self.assertEqual(monitor_options(listener.fileno()),
                ("-chardev", f"socket,id=mallowqmp,fd={listener.fileno()},server=on,wait=off",
                 "-mon", "chardev=mallowqmp,mode=control"))
            with self.assertRaises(ValueError):
                monitor_options(client.fileno())

    def test_handshake_events_and_allowed_operations(self):
        def handle(peer, receive, reply):
            for expected, value in (("query-status", {"running": True, "status": "running"}),
                                    ("query-status", {"running": True, "status": "running"}),
                                    ("stop", {}), ("query-status", {"running": False, "status": "paused"}),
                                    ("query-status", {"running": False, "status": "paused"}),
                                    ("cont", {}), ("query-status", {"running": True, "status": "running"}),
                                    ("query-status", {"running": True, "status": "running"}),
                                    ("system_reset", {}),
                                    ("query-status", {"running": True, "status": "running"}),
                                    ("system_powerdown", {})):
                req = receive()
                self.assertEqual(req["execute"], expected)
                peer.sendall(b'{"event":"RESUME"}\r\n')
                reply(req, value)
        qmp = self.fixture(handle)
        self.assertEqual(qmp.action("status")["status"], "running")
        self.assertEqual(qmp.action("pause")["status"], "paused")
        self.assertEqual(qmp.action("resume")["status"], "running")
        self.assertEqual(qmp.action("reset"), {"status": "reset-requested"})
        self.assertEqual(qmp.action("shutdown"), {"status": "shutdown-requested"})

    def test_inherited_listener_survives_unlink_and_parent_close(self):
        client, listener = open_channel()
        fd = listener.fileno()
        program = """
import json, socket, sys
with socket.socket(fileno=int(sys.argv[1])) as server:
    with server.accept()[0] as peer, peer.makefile("rb") as stream:
        peer.sendall(b'{"QMP":{}}\\r\\n')
        for value in ({}, {"running": True, "status": "running"}):
            request = json.loads(stream.readline())
            peer.sendall(json.dumps({"return": value, "id": request["id"]}).encode()+b"\\r\\n")
        # GUI detachment is EOF, not a signal/termination request.
        sys.exit(0 if peer.recv(1) == b"" else 4)
"""
        with client, listener:
            process = subprocess.Popen([sys.executable, "-c", program, str(fd)], pass_fds=(fd,))
            try:
                listener.close()
                qmp = QMPClient(client, timeout=2)
                self.assertEqual(qmp.action("status")["status"], "running")
                qmp.close()
                self.assertEqual(process.wait(timeout=3), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=3)

    def test_arbitrary_command_rejected_before_io(self):
        client, listener = open_channel()
        with client, listener:
            qmp = QMPClient(client)
            with self.assertRaises(ValueError):
                qmp.action("human-monitor-command")

    def test_mixed_event_reply_invalidates_channel(self):
        for mixed in ({"event": "STOP", "return": {}},
                      {"event": "STOP", "id": 2, "return": {"status": "running", "running": True}},
                      {"event": None}, {"event": "STOP", "error": {}},
                      {"event": "STOP", "QMP": {}}):
            with self.subTest(mixed=mixed):
                def handle(peer, receive, reply):
                    req = receive()
                    valid = {"return": {"status": "running", "running": True}, "id": req["id"]}
                    peer.sendall((json.dumps(mixed) + "\r\n" + json.dumps(valid) + "\r\n").encode())
                qmp = self.fixture(handle)
                with self.assertRaises(QMPError):
                    qmp.action("status")
                self.assertTrue(qmp.closed)

    def test_mixed_greeting_invalidates_channel_before_command(self):
        for key in ("event", "return", "error", "id"):
            with self.subTest(key=key):
                client, listener = open_channel()
                with client, listener, listener.accept()[0] as peer:
                    peer.settimeout(1)
                    peer.sendall((json.dumps({"QMP": {}, key: None}) + "\r\n").encode())
                    qmp = QMPClient(client, timeout=0.5)
                    with self.assertRaises(QMPError):
                        qmp.action("status")
                    self.assertTrue(qmp.closed)
                    self.assertEqual(peer.recv(1), b"")

    def test_mixed_response_greeting_invalidates_channel(self):
        def handle(peer, receive, reply):
            req = receive()
            peer.sendall((json.dumps({"QMP": {}, "id": req["id"], "return": {
                "status": "running", "running": True}}) + "\r\n").encode())
        qmp = self.fixture(handle)
        with self.assertRaises(QMPError):
            qmp.action("status")
        self.assertTrue(qmp.closed)

    def test_wrong_response_id_invalidates_channel(self):
        def handle(peer, receive, reply):
            receive()
            peer.sendall(b'{"return":{},"id":999}\r\n')
        qmp = self.fixture(handle)
        with self.assertRaises(QMPError):
            qmp.action("status")
        self.assertTrue(qmp.closed)
        with self.assertRaises(QMPError):
            qmp.action("pause")

    def test_qmp_error_no_retry(self):
        def handle(peer, receive, reply):
            req = receive()
            self.assertEqual(req["execute"], "query-status")
            reply(req, {"status": "running", "running": True})
            req = receive()
            self.assertEqual(req["execute"], "stop")
            peer.sendall(json.dumps({"error":{"class":"GenericError","desc":"fixture"},"id":req["id"]}).encode()+b"\r\n")
        qmp = self.fixture(handle)
        with self.assertRaises(QMPError):
            qmp.action("pause")
        self.assertTrue(qmp.closed)

    def test_mutation_rechecks_current_state_and_does_not_send_stale_action(self):
        def handle(peer, receive, reply):
            req = receive()
            self.assertEqual(req["execute"], "query-status")
            reply(req, {"running": False, "status": "paused"})
            req = receive()
            self.assertEqual(req["execute"], "query-status")
            reply(req, {"running": False, "status": "paused"})
            req = receive()
            self.assertEqual(req["execute"], "query-status")
            reply(req, {"running": False, "status": "paused"})
            req = receive()
            self.assertEqual(req["execute"], "cont")
            reply(req, {})
            req = receive()
            self.assertEqual(req["execute"], "query-status")
            reply(req, {"running": True, "status": "running"})
        qmp = self.fixture(handle)
        self.assertEqual(qmp.action("reset"), {"status": "paused", "running": False, "action_applied": False})
        self.assertFalse(qmp.closed)
        self.assertEqual(qmp.action("shutdown")["action_applied"], False)
        self.assertEqual(qmp.action("resume")["status"], "running")

    def test_reject_duplicate_response_keys(self):
        def handle(peer, receive, reply):
            req = receive()
            peer.sendall(b'{"return":{"status":"running","status":"paused","running":true},"id":'
                         + str(req["id"]).encode() + b'}\r\n')
        qmp = self.fixture(handle)
        with self.assertRaises(QMPError):
            qmp.action("status")
        self.assertTrue(qmp.closed)

    def test_oversized_message_and_timeout(self):
        for send in (True, False):
            client, listener = open_channel()
            with client, listener, listener.accept()[0] as peer:
                qmp = QMPClient(client, timeout=0.05)
                if send:
                    peer.sendall(b"x" * 65537)
                with self.assertRaises(QMPError):
                    qmp.action("status")
                self.assertTrue(qmp.closed)


if __name__ == "__main__":
    unittest.main()
