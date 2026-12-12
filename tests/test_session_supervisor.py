#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
SUPERVISOR=ROOT/"companion-shell/standalone/session_supervisor.py"


class SupervisorTests(unittest.TestCase):
    def test_idle_wait_blocks_without_periodic_timeout_and_observes_child_exit(self):
        code = """
import importlib.util, selectors, sys
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
waits = []
class ObservedSelector(selectors.DefaultSelector):
    def select(self, timeout=None):
        waits.append(timeout)
        return super().select(timeout)
with patch.object(selectors, 'DefaultSelector', ObservedSelector):
    assert m.supervise([sys.executable, '-c', 'import time; time.sleep(.8); raise SystemExit(7)'], sys.argv[2]) == 7
assert waits == [None], waits
assert not list(Path(sys.argv[2]).iterdir())
"""
        with tempfile.TemporaryDirectory(prefix="mm-idle-") as runtime:
            subprocess.run([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime], check=True, timeout=5)

    def test_blocked_sigchld_still_observes_child_exit_without_ipc(self):
        code = """
import importlib.util, os, selectors, signal, sys
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
waits = []
class ObservedSelector(selectors.DefaultSelector):
    def select(self, timeout=None):
        waits.append(timeout)
        return super().select(timeout)
old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})
try:
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    with patch.object(selectors, 'DefaultSelector', ObservedSelector), patch.object(os, 'pidfd_open', side_effect=OSError('unsupported'), create=True):
        assert m.supervise([sys.executable, '-c', 'import time; time.sleep(.3); raise SystemExit(7)'], sys.argv[2]) == 7
    assert waits and all(timeout is not None and 0 <= timeout <= .2 for timeout in waits), waits
    assert signal.pthread_sigmask(signal.SIG_BLOCK, []) == blocked
    assert not list(Path(sys.argv[2]).iterdir())
finally:
    signal.pthread_sigmask(signal.SIG_SETMASK, old)
"""
        with tempfile.TemporaryDirectory(prefix="mm-blocked-") as runtime:
            subprocess.run([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime], check=True, timeout=3)

    @unittest.skipUnless(hasattr(os, "pidfd_open"), "pidfd unavailable")
    def test_blocked_sigchld_pidfd_waits_without_polling(self):
        try:
            os.close(os.pidfd_open(os.getpid()))
        except OSError:
            self.skipTest("pidfd syscall unavailable")
        code = """
import importlib.util, selectors, signal, sys
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
waits = []
class ObservedSelector(selectors.DefaultSelector):
    def select(self, timeout=None):
        waits.append(timeout)
        return super().select(timeout)
old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})
try:
    with patch.object(selectors, 'DefaultSelector', ObservedSelector):
        assert m.supervise([sys.executable, '-c', 'import time; time.sleep(.8); raise SystemExit(7)'], sys.argv[2]) == 7
    assert waits == [None], waits
    assert signal.SIGCHLD in signal.pthread_sigmask(signal.SIG_BLOCK, [])
finally:
    signal.pthread_sigmask(signal.SIG_SETMASK, old)
"""
        with tempfile.TemporaryDirectory(prefix="mm-pidfd-") as runtime:
            subprocess.run([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime], check=True, timeout=5)

    @unittest.skipUnless(hasattr(os, "pidfd_open"), "pidfd unavailable")
    def test_blocked_sigchld_recovers_from_pidfd_registration_failure(self):
        try:
            os.close(os.pidfd_open(os.getpid()))
        except OSError:
            self.skipTest("pidfd syscall unavailable")
        code = """
import importlib.util, os, selectors, signal, sys
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
waits = []
rejected = []
class ObservedSelector(selectors.DefaultSelector):
    def register(self, fileobj, events, data=None):
        if isinstance(fileobj, int):
            rejected.append(fileobj)
            raise OSError('pidfd registration unavailable')
        return super().register(fileobj, events, data)
    def select(self, timeout=None):
        waits.append(timeout)
        return super().select(timeout)
old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})
try:
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, [])
    with patch.object(selectors, 'DefaultSelector', ObservedSelector):
        assert m.supervise([sys.executable, '-c', 'import time; time.sleep(.3); raise SystemExit(7)'], sys.argv[2]) == 7
        assert waits and all(timeout is not None and 0 <= timeout <= .2 for timeout in waits), waits
        assert len(rejected) == 1, rejected
        try:
            os.fstat(rejected[0])
        except OSError:
            pass
        else:
            raise AssertionError('pidfd leaked')
        assert signal.pthread_sigmask(signal.SIG_BLOCK, []) == blocked
        assert not list(Path(sys.argv[2]).iterdir())
finally:
    signal.pthread_sigmask(signal.SIG_SETMASK, old)
"""
        with tempfile.TemporaryDirectory(prefix="mm-pidfd-register-") as runtime:
            subprocess.run([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime], check=True, timeout=5)

    def test_idle_wait_wakes_for_stop_and_restores_signal_state(self):
        code = """
import importlib.util, os, selectors, signal, socket, sys, threading, time
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGCHLD)}
entered = threading.Event()
class ObservedSelector(selectors.DefaultSelector):
    def select(self, timeout=None):
        entered.set()
        return super().select(timeout)
def stop():
    if entered.wait(1):
        time.sleep(.05)
        os.kill(os.getpid(), signal.SIGTERM)
reader, writer = socket.socketpair()
with reader, writer:
    writer.setblocking(False)
    old_fd = signal.set_wakeup_fd(writer.fileno())
    sender = threading.Thread(target=stop, daemon=True)
    try:
        with patch.object(selectors, 'DefaultSelector', ObservedSelector):
            sender.start()
            assert m.supervise([sys.executable, '-c', 'import time; time.sleep(2)'], sys.argv[2]) == 0
        sender.join(timeout=2)
        assert entered.is_set()
        assert not list(Path(sys.argv[2]).iterdir())
        assert {sig: signal.getsignal(sig) for sig in previous} == previous
        assert signal.set_wakeup_fd(writer.fileno()) == writer.fileno()
    finally:
        signal.set_wakeup_fd(old_fd)
"""
        with tempfile.TemporaryDirectory(prefix="mm-wakeup-") as runtime:
            subprocess.run([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime], check=True, timeout=5)

    def test_private_socket_controls_only_owned_child(self):
        with tempfile.TemporaryDirectory(prefix="mm-test-") as root:
            runtime=Path(root)
            child_script=runtime/"child.py"
            marker=runtime/"marker.json"
            child_script.write_text(
                "import os,sys,time,json,signal\n"
                "from pathlib import Path\n"
                "marker=Path(sys.argv[1]); marker.write_text(json.dumps({'socket':os.environ['MARSHMALLOW_SESSION_CONTROL'],'pid':os.getpid()}))\n"
                "def stop(*args): marker.with_suffix('.stopped').write_text('terminated'); sys.exit(0)\n"
                "signal.signal(signal.SIGTERM,stop)\n"
                "while True: time.sleep(0.05)\n")
            code=("import importlib.util,sys;"
                  "s=importlib.util.spec_from_file_location('supervisor',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
                  "sys.exit(m.supervise([sys.executable,sys.argv[3],sys.argv[4]],sys.argv[2]))")
            proc=subprocess.Popen([sys.executable,"-B","-c",code,str(SUPERVISOR),root,str(child_script),str(marker)])
            try:
                deadline=time.monotonic()+5
                while not marker.exists() and time.monotonic()<deadline:
                    time.sleep(.02)
                data=json.loads(marker.read_text())
                path=Path(data["socket"])
                self.assertTrue(path.is_socket())
                self.assertEqual(path.parent.stat().st_mode & 0o077,0)
                def request(value):
                    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
                        client.settimeout(2)
                        client.connect(str(path))
                        client.sendall(value)
                        return client.recv(32)
                self.assertEqual(request(b"probe\n"),b"ready\n")
                self.assertEqual(request(b"status\n"),b"ready\n")
                # SOCK_STREAM has no message boundaries: fragmented valid
                # requests work, and multiple commands in one frame do not.
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
                    client.settimeout(2)
                    client.connect(str(path))
                    client.sendall(b"pro")
                    time.sleep(.03)
                    client.sendall(b"be\n")
                    self.assertEqual(client.recv(32),b"ready\n")
                self.assertEqual(request(b"logout\nprobe\n"),b"denied\n")
                self.assertEqual(request(b"x"*32),b"denied\n")
                self.assertIsNone(proc.poll())
                self.assertEqual(request(b"terminate-all\n"),b"denied\n")
                self.assertIsNone(proc.poll())
                self.assertEqual(request(b"logout\n"),b"accepted\n")
                self.assertEqual(proc.wait(timeout=5),0)
                self.assertTrue(marker.with_suffix(".stopped").is_file())
                self.assertFalse(path.exists())
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try: proc.wait(timeout=5)
                    except subprocess.TimeoutExpired: proc.kill();proc.wait()

    def test_stalled_logout_is_observable_without_killing_or_replaying(self):
        with tempfile.TemporaryDirectory(prefix="mm-stall-") as root:
            runtime=Path(root)
            child_script=runtime/"child.py"
            marker=runtime/"marker.json"
            child_script.write_text(
                "import os,sys,time,json,signal\n"
                "from pathlib import Path\n"
                "marker=Path(sys.argv[1])\n"
                "def stop(*args): marker.with_suffix('.terms').open('a').write('term\\n')\n"
                "signal.signal(signal.SIGTERM,stop)\n"
                "marker.write_text(json.dumps({'socket':os.environ['MARSHMALLOW_SESSION_CONTROL'],'pid':os.getpid()}))\n"
                "while True: time.sleep(.02)\n")
            code=("import importlib.util,sys;"
                  "s=importlib.util.spec_from_file_location('supervisor',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
                  "sys.exit(m.supervise([sys.executable,sys.argv[3],sys.argv[4]],sys.argv[2],stop_timeout=.1))")
            proc=subprocess.Popen([sys.executable,"-B","-c",code,str(SUPERVISOR),root,str(child_script),str(marker)])
            data=None
            try:
                deadline=time.monotonic()+5
                while not marker.exists() and time.monotonic()<deadline: time.sleep(.02)
                data=json.loads(marker.read_text())
                def request(message):
                    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
                        client.settimeout(2);client.connect(data["socket"]);client.sendall(message);return client.recv(32)
                self.assertEqual(request(b"logout\n"),b"accepted\n")
                time.sleep(.2)
                self.assertEqual(request(b"status\n"),b"stalled\n")
                self.assertEqual(request(b"probe\n"),b"denied\n")
                self.assertEqual(request(b"logout\n"),b"denied\n")
                self.assertIsNone(proc.poll())
                self.assertEqual(marker.with_suffix(".terms").read_text(),"term\n")
            finally:
                if data:
                    try: os.kill(data["pid"],signal.SIGKILL)
                    except ProcessLookupError: pass
                if proc.poll() is None:
                    try: proc.wait(timeout=3)
                    except subprocess.TimeoutExpired: proc.kill();proc.wait()

    def test_stop_request_survives_simultaneous_child_exit(self):
        # Deliver both events in one selector wakeup, before TERM can be forwarded.
        code = """
import importlib.util, selectors, signal, sys
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class Child:
    returncode = None
    def poll(self): return self.returncode
child = Child()
def wake(self, timeout=None):
    signal.raise_signal(signal.SIGTERM)
    child.returncode = 7
    return []
with patch.object(m.subprocess, 'Popen', return_value=child), patch.object(selectors.DefaultSelector, 'select', wake):
    result = m.run_session(['fake'], sys.argv[2], {})
    assert result == (7, True), result
"""
        with tempfile.TemporaryDirectory(prefix="mm-stop-exit-") as runtime:
            subprocess.run([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime], check=True, timeout=5)

    def test_signal_during_child_creation_is_not_lost(self):
        # Isolate the signal from the test runner. Inject at the exact Popen
        # boundary, rather than relying on a timing-sensitive real startup.
        code = """
import importlib.util, signal, sys
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('supervisor', sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
class Child:
    returncode = None
    def poll(self): return self.returncode
    def terminate(self): self.returncode = -signal.SIGTERM
child = Child()
def spawn(*args, **kwargs):
    signal.raise_signal(signal.SIGTERM)
    return child
with patch.object(m.subprocess, 'Popen', side_effect=spawn):
    sys.exit(m.supervise(['fake'], sys.argv[2]))
"""
        with tempfile.TemporaryDirectory(prefix="mm-signal-") as runtime:
            result = subprocess.run([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime], timeout=5)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(list(Path(runtime).iterdir()), [])

    def test_logout_survives_client_closing_read_side(self):
        with tempfile.TemporaryDirectory(prefix="mm-logout-") as runtime:
            marker = Path(runtime) / "endpoint"
            child = "import os,sys,time; from pathlib import Path; p=Path(sys.argv[1]); p.with_suffix('.tmp').write_text(os.environ['MARSHMALLOW_SESSION_CONTROL']); p.with_suffix('.tmp').replace(p); time.sleep(30)"
            code = "import importlib.util,sys; s=importlib.util.spec_from_file_location('supervisor',sys.argv[1]); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); sys.exit(m.supervise([sys.executable,'-c',sys.argv[3],sys.argv[4]],sys.argv[2]))"
            proc = subprocess.Popen([sys.executable, "-B", "-c", code, str(SUPERVISOR), runtime, child, str(marker)], start_new_session=True)
            try:
                deadline = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                endpoint = marker.read_text()
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.connect(endpoint)
                    client.shutdown(socket.SHUT_RD)
                    client.sendall(b"logout\n")
                try:
                    result = proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.fail("Supervisor did not stop after accepting logout")
                self.assertEqual(result, 0)
                self.assertFalse(Path(endpoint).exists())
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=3)


if __name__=="__main__":
    unittest.main()
