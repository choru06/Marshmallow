# SPDX-License-Identifier: MIT
"""QMP command-specific reply validation across a real Unix socket."""
import json
import socket
import threading
import unittest

from apps.compat.qmp import QMPClient, QMPError


class ResponseContractTests(unittest.TestCase):
    def exchange(self, action, bad_command=None, bad_reply=None, *, fail=False, ready=True):
        client, peer = socket.socketpair()
        client.settimeout(1)
        peer.settimeout(1)
        seen, errors = [], []
        def server():
            try:
                with peer, peer.makefile('rb') as stream:
                    if not ready:
                        peer.sendall(b'{"QMP":{"version":{},"capabilities":[]}}\r\n')
                    state = 'paused' if action == 'resume' else 'running'
                    for line in stream:
                        req = json.loads(line)
                        command = req['execute']
                        seen.append(command)
                        if command == bad_command:
                            peer.sendall(bad_reply(req['id']))
                            continue
                        if command == 'stop':
                            state = 'paused'
                        elif command == 'cont':
                            state = 'running'
                        value = {'status': state, 'running': state == 'running'} if command == 'query-status' else {}
                        peer.sendall(json.dumps({'id': req['id'], 'return': value}).encode() + b'\r\n')
            except BaseException as exc:
                errors.append(exc)
        worker = threading.Thread(target=server)
        worker.start()
        qmp = QMPClient(client, timeout=1)
        qmp.ready = ready
        try:
            if fail:
                with self.assertRaises(QMPError):
                    qmp.action(action)
                self.assertTrue(qmp.closed)
                with self.assertRaises(QMPError):
                    qmp.action(action)
            else:
                result = qmp.action(action)
                self.assertFalse(qmp.closed)
                return result
        finally:
            qmp.close()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])
        return seen

    @staticmethod
    def reply(value):
        return lambda identity: json.dumps({'id': identity, 'return': value}).encode() + b'\r\n'

    def test_invalid_capabilities_ack_never_sends_query_or_mutation(self):
        for value in (None, False, [], 'ok', 1):
            with self.subTest(value=value):
                self.assertEqual(self.exchange('reset', 'qmp_capabilities', self.reply(value),
                                               fail=True, ready=False), ['qmp_capabilities'])

    def test_nonobject_mutation_ack_never_reports_success_or_retries(self):
        for action, command in (('reset', 'system_reset'), ('shutdown', 'system_powerdown'),
                                ('pause', 'stop'), ('resume', 'cont')):
            for value in (None, True, [], 'ok', 3):
                with self.subTest(action=action, value=value):
                    self.assertEqual(self.exchange(action, command, self.reply(value), fail=True),
                                     ['query-status', command])

    def test_wrong_wire_encoding_is_rejected_before_mutation(self):
        for encoding in ('utf-16-le', 'utf-16-be', 'utf-32-le', 'utf-32-be', 'utf-8-sig'):
            with self.subTest(encoding=encoding):
                def reply(identity):
                    return json.dumps({'id': identity, 'return': {'status': 'running', 'running': True}}).encode(encoding) + b'\n'
                self.assertEqual(self.exchange('reset', 'query-status', reply, fail=True), ['query-status'])

    def test_inconsistent_running_flag_never_becomes_known_status(self):
        for status, running in (('running', False), ('paused', True)):
            with self.subTest(status=status, running=running):
                self.assertEqual(self.exchange('reset', 'query-status',
                                               self.reply({'status': status, 'running': running}), fail=True), ['query-status'])

    def test_valid_commands_and_future_object_members_remain_supported(self):
        for action, status in (('status', 'running'), ('pause', 'paused'), ('resume', 'running'),
                               ('reset', 'reset-requested'), ('shutdown', 'shutdown-requested')):
            with self.subTest(action=action):
                self.assertEqual(self.exchange(action, ready=False)['status'], status)
        self.assertEqual(self.exchange('reset', 'system_reset', self.reply({'future': 'value'})),
                         {'status': 'reset-requested'})
