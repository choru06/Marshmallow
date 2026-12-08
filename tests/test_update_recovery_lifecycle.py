"""Deterministic update status controller signal ordering, without a Qt runtime."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1] / 'companion-shell/standalone'
sys.path.insert(0, str(HERE))


class Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, *args):
        for callback in self.callbacks[:]:
            callback(*args)


class SignalProperty:
    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, instance, owner):
        if instance is None:
            return self
        return instance.__dict__.setdefault(self.name, Signal())


class Object:
    def __init__(self, parent=None):
        pass


class Process:
    ProcessState = SimpleNamespace(NotRunning=0, Running=1)
    ExitStatus = SimpleNamespace(NormalExit=0, CrashExit=1)
    ProcessError = SimpleNamespace(FailedToStart=0)

    def __init__(self, parent):
        self.readyReadStandardOutput = Signal()
        self.finished = Signal()
        self.errorOccurred = Signal()
        self.running = False
        self.starts = self.kills = 0
        self.raw = bytearray()

    @staticmethod
    def nullDevice():
        return '/dev/null'

    def setStandardErrorFile(self, path):
        pass

    def state(self):
        return self.ProcessState.Running if self.running else self.ProcessState.NotRunning

    def start(self, program, arguments):
        self.starts += 1
        self.running = True
        self.raw.clear()

    def read(self, count):
        result = bytes(self.raw[:count])
        del self.raw[:count]
        return result

    def bytesAvailable(self):
        return len(self.raw)

    def kill(self):
        self.kills += 1

    def finish(self, data=b'', code=0, status=0):
        self.raw.extend(data)
        self.running = False
        self.finished.emit(code, status)

    def waitForFinished(self, timeout):
        self.finish(code=1, status=self.ExitStatus.CrashExit)
        return True


class Timer:
    def __init__(self, parent):
        self.timeout = Signal()
        self.active = False

    def setSingleShot(self, enabled):
        pass

    def setTimerType(self, timer_type):
        pass

    def start(self, interval):
        self.active = True

    def stop(self):
        self.active = False


def load_controller():
    core = SimpleNamespace(QObject=Object, Property=lambda *a, **k: property,
                           QProcess=Process, QTimer=Timer, Signal=SignalProperty,
                           Slot=lambda *a, **k: lambda f: f,
                           Qt=SimpleNamespace(TimerType=SimpleNamespace(PreciseTimer=0)))
    spec = importlib.util.spec_from_file_location('update_recovery_test', HERE / 'update_recovery_ui.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'PySide6': SimpleNamespace(QtCore=core), 'PySide6.QtCore': core}):
        spec.loader.exec_module(module)
    return module.UpdateRecoveryController


REPORT = json.dumps({'schemaVersion': 1, 'journal': 'none', 'installation': 'verified',
                     'checkpoint': 'verified', 'optionalDriftCount': 0, 'next': 'rollback-preview'}).encode()


class UpdateLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        clock = patch('time.clock_gettime', side_effect=lambda kind: self.now)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.host = load_controller()(timeout_ms=1000)
        self.events = []
        self.host.changed.connect(lambda: self.events.append((self.host.busy, self.host.command)))

    def test_late_completion_is_rejected_without_timer_callback(self):
        self.host.refresh()
        self.now = 101.0
        self.host.process.finish(REPORT)
        self.assertFalse(self.host.busy)
        self.assertEqual(self.host.command, '')
        self.assertEqual(self.host.summary, '')
        self.assertIn((time.CLOCK_BOOTTIME,), [call.args for call in self.clock.call_args_list])

    def test_close_from_busy_signal_never_starts_process(self):
        self.host.changed.connect(lambda: self.host.close() if self.host.busy else None)
        self.host.refresh()
        self.assertEqual(self.host.process.starts, 0)
        self.assertFalse(self.host.deadline.active)
        self.assertFalse(self.host.busy)

    def test_close_invalidates_before_reentrant_finished_signal(self):
        self.host.refresh()
        self.host.close()
        self.assertEqual(self.events, [(True, '')])
        self.assertFalse(self.host.busy)
        self.assertEqual(self.host.command, '')
        self.host.process.finish(REPORT)
        self.host.refresh()
        self.assertEqual(self.host.process.starts, 1)
        self.assertEqual(self.events, [(True, '')])

    def test_clock_unavailable_never_starts_observation(self):
        self.clock.side_effect = OSError('clock unavailable')
        self.host.refresh()
        self.assertEqual(self.host.process.starts, 0)
        self.assertFalse(self.host.busy)
        self.assertEqual(self.host.command, '')

    def test_normal_completion_retry_and_overflow(self):
        self.host.refresh()
        self.now = 100.5
        self.host.process.finish(REPORT)
        self.assertIn('rollback --standalone', self.host.command)
        self.assertFalse(self.host.busy)
        self.host.refresh()
        self.assertEqual(self.host.command, '')
        self.host.process.finish(b'x' * 16385)
        self.assertEqual(self.host.command, '')
        self.assertFalse(self.host.busy)
        self.host.refresh()
        self.host.process.finish(REPORT)
        self.assertIn('rollback --standalone', self.host.command)
        self.assertEqual(self.host.process.starts, 3)

    def test_timeout_and_failed_start_clear_state(self):
        self.host.refresh()
        self.host.deadline.timeout.emit()
        self.assertEqual(self.host.process.kills, 1)
        self.host.process.finish(REPORT)
        self.assertEqual(self.host.command, '')
        self.host.refresh()
        self.host.process.running = False
        self.host.process.errorOccurred.emit(Process.ProcessError.FailedToStart)
        self.assertFalse(self.host.busy)
        self.assertEqual(self.host.command, '')


try:
    from PySide6.QtCore import QCoreApplication, QProcess
except ImportError:
    QCoreApplication = None


@unittest.skipUnless(QCoreApplication is not None, 'Qt runtime not installed')
class RealQtLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        from update_recovery_ui import UpdateRecoveryController
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'touch_session.py').write_text('print(' + repr(REPORT.decode()) + ')')
        self.host = UpdateRecoveryController(root=root, timeout_ms=30000)
        self.addCleanup(self.host.close)

    def test_real_process_normal_then_expired_completion(self):
        now = [100.0]
        with patch('time.clock_gettime', side_effect=lambda kind: now[0]):
            self.host.refresh()
            self.assertTrue(self.host.process.waitForFinished(5000))
            self.assertFalse(self.host.busy)
            self.assertIn('rollback --standalone', self.host.command)
            self.host.refresh()
            now[0] = 131.0
            self.assertTrue(self.host.process.waitForFinished(5000))
            self.assertFalse(self.host.busy)
            self.assertEqual(self.host.command, '')

    def test_real_direct_signal_close_prevents_dispatch(self):
        self.host.changed.connect(self.host.close)
        self.host.refresh()
        self.assertEqual(self.host.process.state(), QProcess.ProcessState.NotRunning)
        self.assertFalse(self.host.deadline.isActive())
        self.assertFalse(self.host.busy)


if __name__ == '__main__':
    unittest.main()
