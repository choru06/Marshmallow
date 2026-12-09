# SPDX-License-Identifier: MIT
import json
import socket
import threading
import unittest
from unittest.mock import patch
from apps.compat import qmp

class QmpDeadlineTests(unittest.TestCase):
    def run_action(self, expire_on=None):
        clock = [10.0]
        seen = []
        errors = []
        client, peer = socket.socketpair()
        client.settimeout(1)
        peer.settimeout(1)
        def server():
            try:
                with peer, peer.makefile('rb') as stream:
                    for line in stream:
                        request = json.loads(line)
                        command = request['execute']
                        seen.append(command)
                        value = {'running': True, 'status': 'running'} if command == 'query-status' else {}
                        if command == expire_on:
                            clock[0] += 60
                        peer.sendall(json.dumps({'id': request['id'], 'return': value}).encode()+b'\n')
            except (BrokenPipeError, ConnectionResetError) as error:
                # The client can close before draining the deliberately late
                # reply. Only this expected expiry may reset the peer.
                if expire_on not in seen or clock[0] == 10.0:
                    errors.append(error)
            except OSError as error:
                errors.append(error)
        worker = threading.Thread(target=server)
        worker.start()
        obj = qmp.QMPClient(client, timeout=1)
        obj.ready = True
        try:
            with patch.object(qmp.time, 'clock_gettime', side_effect=lambda _: clock[0]):
                if expire_on:
                    with self.assertRaises(qmp.QMPError):
                        obj.action('reset')
                    self.assertTrue(obj.closed)
                    with self.assertRaises(qmp.QMPError):
                        obj.action('reset')
                else:
                    self.assertEqual(obj.action('reset'), {'status':'reset-requested'})
        finally:
            obj.close()
            worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        return seen
    def test_status_expiry_prevents_mutation(self):
        self.assertEqual(self.run_action('query-status'), ['query-status'])
    def test_late_mutation_reply_is_not_success(self):
        self.assertEqual(self.run_action('system_reset'), ['query-status','system_reset'])
    def test_normal_action(self):
        self.assertEqual(self.run_action(), ['query-status','system_reset'])
    def test_buffered_response_expiring_during_decode_is_rejected(self):
        a, b = socket.socketpair()
        with a, b:
            client = qmp.QMPClient(a, timeout=1)
            client.ready = True
            client.buffer.extend(b'{"id":1,"return":{"status":"running","running":true}}\n')
            clock = [10.0]
            loads = json.loads
            def decode(*args, **kwargs):
                value = loads(*args, **kwargs)
                clock[0] += 60
                return value
            with patch.object(qmp.time, 'clock_gettime', side_effect=lambda _: clock[0]), \
                    patch.object(qmp.json, 'loads', side_effect=decode):
                with self.assertRaises(qmp.QMPError):
                    client.action('status')
            self.assertTrue(client.closed)

    def test_clock_error_closes_channel(self):
        a,b=socket.socketpair()
        with a,b:
            c=qmp.QMPClient(a, timeout=0.05)
            with patch.object(qmp.time,'clock_gettime',side_effect=OSError('clock unavailable')):
                with self.assertRaises(qmp.QMPError):c.action('status')
            self.assertTrue(c.closed)
