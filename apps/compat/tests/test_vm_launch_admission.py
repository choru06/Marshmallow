# SPDX-License-Identifier: MIT
"""QMP setup must finish before a detached VM supervisor is launched."""
import errno
import os
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch

from apps.compat import qmp
from apps.native import compat_vm as vm


class VMAdmissionTests(unittest.TestCase):
    def test_second_socket_failure_releases_listener(self):
        original = socket.socket
        opened = []

        def allocate(*args, **kwargs):
            if opened:
                raise OSError(errno.EMFILE, 'fixture socket limit')
            opened.append(original(*args, **kwargs))
            return opened[-1]

        try:
            with patch.object(qmp.socket, 'socket', side_effect=allocate):
                with self.assertRaises(OSError) as error:
                    qmp.open_channel()
            self.assertEqual(error.exception.errno, errno.EMFILE)
            self.assertEqual(opened[0].fileno(), -1)
        finally:
            for sock in opened:
                sock.close()

    def test_qmp_setup_failure_never_launches_supervisor(self):
        client, listener = qmp.open_channel()
        before = len(os.listdir('/proc/self/fd')) - 2
        children = []
        original = subprocess.Popen

        def launch(*args, **kwargs):
            child = original([sys.executable, '-c', 'import time; time.sleep(30)'],
                             **kwargs)
            children.append(child)
            return child

        try:
            with patch.object(vm.os, 'geteuid', return_value=1000), \
                    patch.object(vm, 'vm_payload', return_value='fixture'), \
                    patch.object(vm, 'open_channel', return_value=(client, listener)), \
                    patch.object(socket.socket, 'setblocking', side_effect=OSError(errno.EIO, 'fixture')), \
                    patch.object(vm.subprocess, 'Popen', side_effect=launch) as spawn:
                with self.assertRaises(OSError):
                    vm.start_vm(object())
                spawn.assert_not_called()
            self.assertEqual(client.fileno(), -1)
            self.assertEqual(listener.fileno(), -1)
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        finally:
            client.close()
            listener.close()
            for child in children:
                child.kill()
                child.wait(timeout=3)

    def test_spawn_failure_releases_both_endpoints(self):
        client, listener = qmp.open_channel()
        with client, listener, patch.object(vm.os, 'geteuid', return_value=1000), \
                patch.object(vm, 'vm_payload', return_value='fixture'), \
                patch.object(vm, 'open_channel', return_value=(client, listener)), \
                patch.object(vm.subprocess, 'Popen', side_effect=OSError(errno.EAGAIN, 'fixture')):
            with self.assertRaises(OSError):
                vm.start_vm(object())
            self.assertEqual(client.fileno(), -1)
            self.assertEqual(listener.fileno(), -1)

    def test_successful_launch_retains_control_and_detach_is_eof(self):
        program = """
import json, socket, sys
with socket.socket(fileno=int(sys.argv[1])) as listener:
    with listener.accept()[0] as peer, peer.makefile('rb') as stream:
        peer.sendall(b'{"QMP":{}}\\n')
        for value in ({}, {'status':'running','running':True}):
            request = json.loads(stream.readline())
            peer.sendall(json.dumps({'id':request['id'],'return':value}).encode()+b'\\n')
        sys.exit(0 if peer.recv(1) == b'' else 7)
"""
        original = subprocess.Popen
        children = []

        def launch(argv, **kwargs):
            self.assertEqual(kwargs['pass_fds'], (int(argv[-1]),))
            child = original([sys.executable, '-c', program, argv[-1]], **kwargs)
            children.append(child)
            return child

        try:
            with patch.object(vm.os, 'geteuid', return_value=1000), \
                    patch.object(vm, 'vm_payload', return_value='fixture'), \
                    patch.object(vm.subprocess, 'Popen', side_effect=launch):
                managed = vm.start_vm(object())
            self.addCleanup(managed.detach)
            self.assertEqual(managed.control('status'), {'status':'running','running':True})
            managed.detach()
            self.assertEqual(managed.process.wait(timeout=3), 0)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=3)
