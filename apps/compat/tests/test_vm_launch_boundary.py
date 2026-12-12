# SPDX-License-Identifier: MIT
"""Real launch media/lock/socket boundaries; QEMU execution is not performed."""
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.compat import vm, tpm


class VMBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        if os.geteuid() == 0:
            user = patch.object(vm.os, 'geteuid', return_value=1000)
            user.start()
            self.addCleanup(user.stop)
        self.binary = self.root / 'qemu'
        self.binary.write_bytes(b'fixture')
        self.binary.chmod(0o700)
        self.disk = self.root / 'guest.raw'
        self.disk.write_bytes(bytes(1024**2))
        self.disk.chmod(0o600)
        self.iso = self.root / 'boot.iso'
        self.iso.write_bytes(bytes(4096))
        self.code = self.root / 'code.fd'
        self.code.write_bytes(bytes(1966080))
        self.vars = self.root / 'vars.fd'
        self.vars.write_bytes(bytes(131072))
        self.vars.chmod(0o600)
        self.state = self.root / 'state'
        tpm.create_state(str(self.state))
        self.sidecar = self.root / 'fake-swtpm'
        self.sidecar.write_text('#!' + sys.executable + '\n' + '''
import os, socket, sys
p = sys.argv[sys.argv.index('--ctrl')+1].split(',')[1].split('=',1)[1]
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
    s.bind(p)
    os.chmod(p, 0o600)
    s.listen(1)
    s.settimeout(1)
    try:
        c, _ = s.accept()
        c.close()
    except TimeoutError:
        pass
''')
        self.sidecar.chmod(0o700)

    def plan(self, use_tpm=False):
        request = vm.VMRequest(str(self.disk), str(self.iso), 2048, 2, 'tcg', True,
                               'uefi', str(self.code), str(self.vars),
                               str(self.state) if use_tpm else '')
        return vm.make_vm_plan(request, lookup=lambda name: str(
            self.sidecar if name == 'swtpm' else self.binary),
            machine='x86_64', kvm_check=lambda: False)

    def edit(self, path):
        with path.open('r+b') as stream:
            stream.write(b'change')

    def test_nvram_changed_during_lock(self):
        plan = self.plan()
        lock = vm.fcntl.flock

        def change(fd, op):
            lock(fd, op)
            if os.path.samestat(os.fstat(fd), self.vars.stat()):
                self.edit(self.vars)

        with patch.object(vm.fcntl, 'flock', side_effect=change), patch.object(
                vm.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                vm.execute_vm(plan)
            run.assert_not_called()

    def test_nvram_edit_during_lock_with_unchanged_timestamps(self):
        plan = self.plan()
        original = self.vars.stat()
        lock, stat, fstat = vm.fcntl.flock, os.stat, os.fstat

        def same_tick(info):
            # Only the NVRAM contents change within this clock tick.
            return original if os.path.samestat(info, original) else info

        def change(fd, op):
            lock(fd, op)
            if os.path.samestat(fstat(fd), original):
                with self.vars.open('r+b') as stream:
                    stream.seek(-1, os.SEEK_END)
                    stream.write(b'X')

        with patch.object(vm.fcntl, 'flock', side_effect=change), \
             patch.object(os, 'stat', side_effect=lambda *a, **kw: same_tick(stat(*a, **kw))), \
             patch.object(os, 'fstat', side_effect=lambda fd: same_tick(fstat(fd))), \
             patch.object(vm.subprocess, 'run') as run:
            with self.assertRaises(vm.CompatError):
                vm.execute_vm(plan)
            run.assert_not_called()
        self.assertEqual(self.vars.read_bytes()[-1:], b'X')

    def test_disk_changed_during_sidecar_readiness(self):
        self.check_readiness_change(lambda: self.edit(self.disk))

    def test_iso_replaced_during_sidecar_readiness(self):
        def change():
            self.iso.rename(self.root / 'old.iso')
            self.iso.write_bytes(b'x' * 4096)

        self.check_readiness_change(change)
        self.assertEqual((self.root / 'old.iso').read_bytes(), bytes(4096))

    def test_firmware_code_changed_during_sidecar_readiness(self):
        self.check_readiness_change(lambda: self.edit(self.code))

    def test_nvram_alias_added_during_sidecar_readiness(self):
        self.check_readiness_change(lambda: os.link(self.vars, self.root / 'alias.fd'))
        self.assertTrue(os.path.samefile(self.vars, self.root / 'alias.fd'))

    def check_readiness_change(self, action):
        plan = self.plan(True)
        wait = tpm.wait_socket
        children = []
        spawn = tpm.subprocess.Popen

        def ready(process, path):
            wait(process, path)
            action()

        def record(*args, **kwargs):
            process = spawn(*args, **kwargs)
            children.append(process)
            return process

        with patch.object(tpm, 'wait_socket', side_effect=ready), patch.object(
                tpm.subprocess, 'Popen', side_effect=record), patch.object(
                vm.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                vm.execute_vm(plan)
            run.assert_not_called()
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())

    def check_monitor_change(self, path):
        plan = self.plan()
        options = vm.monitor_options

        def change(fd):
            result = options(fd)
            self.edit(path)
            return result

        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(self.root / 'monitor'))
            listener.listen(1)
            with patch.object(vm, 'monitor_options', side_effect=change), patch.object(
                    vm.subprocess, 'run') as run:
                with self.assertRaises(ValueError):
                    vm.execute_vm(plan, monitor_fd=listener.fileno())
                run.assert_not_called()

    def test_monitor_preparation_changes_media(self):
        self.check_monitor_change(self.disk)

    def test_monitor_preparation_changes_binary(self):
        self.check_monitor_change(self.binary)

    def test_normal_uefi_media_pinned(self):
        plan = self.plan()

        def run(argv, **kwargs):
            self.assertEqual(len(kwargs['pass_fds']), 4)
            for fd, path in zip(kwargs['pass_fds'], (self.disk, self.iso, self.code, self.vars)):
                self.assertTrue(os.path.samestat(os.fstat(fd), path.stat()))
            return type('Result', (), {'returncode': 0})()

        with patch.object(vm.subprocess, 'run', side_effect=run):
            self.assertEqual(vm.execute_vm(plan), 0)


if __name__ == '__main__':
    unittest.main()
