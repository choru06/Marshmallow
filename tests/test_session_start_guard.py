import importlib.util
import os
from pathlib import Path
import selectors
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'companion-shell/standalone/session_start_guard.py'
spec = importlib.util.spec_from_file_location('guard', MODULE)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class StartGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.display = self.root / 'wayland-0'
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.display))
        self.key = guard.session_key(self.display)
        self.command = [sys.executable, '-c', 'raise SystemExit(7)']

    def run_guard(self, command=None, retry=False):
        return guard.run(self.root, self.key, self.command if command is None else command, retry=retry)

    def test_three_failures_block_and_explicit_retry(self):
        for _ in range(3):
            self.assertEqual(self.run_guard(), 7)
        self.assertEqual(guard.status(self.root, self.key), ('blocked', 3))
        with patch.object(guard.subprocess, 'Popen') as spawn:
            self.assertEqual(self.run_guard(), guard.BLOCKED)
            spawn.assert_not_called()
        self.assertEqual(self.run_guard(retry=True), 7)
        self.assertEqual(guard.status(self.root, self.key), ('blocked', 3))
        self.assertEqual(self.run_guard([sys.executable, '-c', 'pass'], retry=True), 0)
        self.assertEqual(guard.status(self.root, self.key), ('ready', 0))

    def test_expiry_and_long_running_failure(self):
        self.assertEqual(guard.recent([1, 2, 3], 124), [])
        self.assertEqual(guard.record_outcome([100, 101], 102, 133, 7, False), [])
        self.assertEqual(guard.record_outcome([100], 101, 102, 7, False), [100, 102])
        with self.assertRaises(ValueError):
            guard.recent([125], 124)

    def test_intentional_exit_does_not_add_failures(self):
        for code in (0, -signal.SIGTERM, 143, 130, 129):
            self.assertEqual(guard.record_outcome([100], 101, 102, code, False), [])
        self.assertEqual(guard.record_outcome([100], 101, 102, 7, True), [])
        self.assertEqual(guard.record_outcome([100], 101, 102, -signal.SIGSEGV, False), [100, 102])

    def test_status_read_only_and_session_isolation(self):
        before = list(self.root.iterdir())
        self.assertEqual(guard.status(self.root, self.key), ('ready', 0))
        self.assertEqual(list(self.root.iterdir()), before)
        self.run_guard()
        other = self.root / 'wayland-1'
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(other))
        self.assertNotEqual(guard.session_key(other), self.key)
        self.assertEqual(guard.status(self.root, guard.session_key(other)), ('ready', 0))

    def test_concurrent_start_refused(self):
        with guard.session_directory(self.root, self.key, create=True) as directory:
            self.assertEqual(guard.status(self.root, self.key), ('active', None))
            with patch.object(guard.subprocess, 'Popen') as spawn:
                self.assertEqual(self.run_guard(), guard.BUSY)
                spawn.assert_not_called()

    def test_corrupt_or_symlink_record_preserved(self):
        self.run_guard()
        state = self.root / self.key / 'state.json'
        state.write_text('bad json')
        with self.assertRaises(ValueError):
            self.run_guard(retry=True)
        self.assertEqual(state.read_text(), 'bad json')
        state.unlink()
        target = self.root / 'other'
        target.write_text('do not modify')
        state.symlink_to(target)
        with self.assertRaises(OSError):
            self.run_guard()
        self.assertEqual(target.read_text(), 'do not modify')

    def test_invalid_runtime_and_display(self):
        with self.assertRaises(FileNotFoundError):
            guard.status(self.root / 'missing', self.key)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.run_guard()
        self.root.chmod(0o700)
        other = self.root / 'link'
        other.symlink_to(self.display)
        with self.assertRaises(ValueError):
            guard.session_key(other)

    def test_exit_signal_forwarded(self):
        # Isolate signal handling in a disposable subprocess.
        code = '''import importlib.util,sys,signal
from unittest.mock import patch
s=importlib.util.spec_from_file_location('guard',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Child:
    def __init__(self): self.code=None
    def poll(self): return self.code
    def terminate(self): self.code=-signal.SIGTERM
    def wait(self,timeout=None):
        if self.code is None: raise m.subprocess.TimeoutExpired('fixture',timeout)
        return self.code
child=Child()
def spawn(*a,**kw):
    signal.raise_signal(signal.SIGTERM)
    return child
with patch.object(m.subprocess,'Popen',side_effect=spawn):
    sys.exit(m.run(sys.argv[2],sys.argv[3],['fixture']))
'''
        result = subprocess.run([sys.executable, '-B', '-c', code, str(MODULE), str(self.root), self.key], timeout=5)
        self.assertEqual(result.returncode, 143)
        self.assertEqual(guard.status(self.root, self.key), ('ready', 0))


    def test_idle_child_wait_has_no_periodic_timeouts(self):
        # The real child exits on its own; an outer process bounds the test
        # even if a regression misses SIGCHLD and hangs the guard.
        code = '''import importlib.util,sys,signal,socket
from unittest.mock import patch
s=importlib.util.spec_from_file_location('guard',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
spawn=m.subprocess.Popen
waits=[]
def observed(*args,**kwargs):
    child=spawn(*args,**kwargs)
    wait=child.wait
    def record(timeout=None):
        waits.append(timeout)
        return wait(timeout=timeout)
    child.wait=record
    return child
signals=(signal.SIGHUP,signal.SIGINT,signal.SIGTERM,signal.SIGCHLD)
previous=[signal.getsignal(sig) for sig in signals]
reader,wake=socket.socketpair()
with reader,wake:
    wake.setblocking(False)
    old=signal.set_wakeup_fd(wake.fileno())
    try:
        with patch.object(m.subprocess,'Popen',side_effect=observed):
            assert m._child([sys.executable,'-c','import time; time.sleep(.5); raise SystemExit(7)'])==(7,False)
        assert not any(t is not None for t in waits), waits
        assert [signal.getsignal(sig) for sig in signals]==previous
        assert signal.set_wakeup_fd(old)==wake.fileno()
    finally:
        signal.set_wakeup_fd(old)
'''
        subprocess.run([sys.executable, '-B', '-c', code, str(MODULE)], check=True, timeout=20)

    def test_real_stop_signals_are_forwarded_once(self):
        # A real child deliberately takes time to finish after SIGTERM. The
        # guard must keep waiting and not send another termination request.
        code = '''import importlib.util,sys,signal,threading,time,os
from pathlib import Path
from unittest.mock import patch
s=importlib.util.spec_from_file_location('guard',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
spawn=m.subprocess.Popen
terms=[]
child_code="""import signal,time,sys
from pathlib import Path
root=Path(sys.argv[1])
def stop(*_):
    (root/'term').touch()
    deadline=time.monotonic()+5
    while not (root/'release').exists() and time.monotonic()<deadline: time.sleep(.01)
    raise SystemExit(0 if (root/'release').exists() else 1)
signal.signal(signal.SIGTERM,stop)
(root/'ready').touch()
while True: time.sleep(.1)
"""
root=Path(sys.argv[2])
def observed(*args,**kwargs):
    child=spawn(*args,**kwargs)
    terminate=child.terminate
    def record():
        terms.append(True)
        terminate()
    child.terminate=record
    return child
def wait_for(path):
    deadline=time.monotonic()+5
    while not path.exists() and time.monotonic()<deadline: time.sleep(.01)
    return path.exists()
def stop_guard():
    if wait_for(root/'ready'):
        os.kill(os.getpid(),signal.SIGTERM)
        if wait_for(root/'term'):
            os.kill(os.getpid(),signal.SIGHUP)
            (root/'release').touch()
thread=threading.Thread(target=stop_guard,daemon=True)
thread.start()
with patch.object(m.subprocess,'Popen',side_effect=observed):
    assert m._child([sys.executable,'-c',child_code,str(root)])==(0,True)
thread.join(3)
assert not thread.is_alive()
assert terms==[True], terms
'''
        with subprocess.Popen([sys.executable, '-B', '-c', code, str(MODULE), str(self.root)],
                              start_new_session=True) as process:
            try:
                self.assertEqual(process.wait(timeout=20), 0)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()

    def test_blocked_sigchld_retains_bounded_poll_fallback(self):
        code = '''import importlib.util,sys,signal
s=importlib.util.spec_from_file_location('guard',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
old=signal.pthread_sigmask(signal.SIG_BLOCK,{signal.SIGCHLD})
try:
    assert m._child([sys.executable,'-c','raise SystemExit(7)'])==(7,False)
    assert signal.SIGCHLD in signal.pthread_sigmask(signal.SIG_BLOCK,[])
finally:
    signal.pthread_sigmask(signal.SIG_SETMASK,old)
'''
        subprocess.run([sys.executable, '-B', '-c', code, str(MODULE)], check=True, timeout=20)



class GuardPidfdTests(unittest.TestCase):
    def observe(self, *, fallback=False, fail_registration=False):
        if not hasattr(os, 'pidfd_open'):
            self.skipTest('pidfd unavailable')
        try:
            fd = os.pidfd_open(os.getpid())
        except OSError:
            self.skipTest('pidfd unavailable')
        os.close(fd)
        original = selectors.DefaultSelector
        waits = []
        class Observed(original):
            def select(self, timeout=None):
                waits.append(timeout)
                return super().select(timeout)
            def register(self, fileobj, events, data=None):
                if fail_registration and isinstance(fileobj, int):
                    raise OSError('fixture registration failure')
                return super().register(fileobj, events, data)
        old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})
        before = len(os.listdir('/proc/self/fd'))
        try:
            with patch.object(guard.selectors, 'DefaultSelector', Observed), \
                 patch.object(guard.os, 'pidfd_open', side_effect=OSError('fixture') if fallback else os.pidfd_open) as open_pidfd:
                self.assertEqual(guard._child([sys.executable,'-c','import time; time.sleep(.7); raise SystemExit(7)']), (7,False))
                self.assertEqual(open_pidfd.call_count, 1)
            self.assertIn(signal.SIGCHLD, signal.pthread_sigmask(signal.SIG_BLOCK, []))
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, old)
        return waits

    def test_pidfd_uses_no_periodic_timeout(self):
        waits = self.observe()
        self.assertTrue(waits)
        self.assertTrue(all(t is None for t in waits), waits)

    def test_pidfd_open_failure_falls_back(self):
        waits = self.observe(fallback=True)
        self.assertTrue(waits)
        self.assertTrue(all(t == .2 for t in waits), waits)

    def test_pidfd_registration_failure_closes_fd_and_falls_back(self):
        waits = self.observe(fail_registration=True)
        self.assertTrue(waits)
        self.assertTrue(all(t == .2 for t in waits), waits)


if __name__ == '__main__':
    unittest.main()
