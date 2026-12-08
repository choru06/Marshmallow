"""Bounded, isolated native-app runtime checks on Linux.

A diagnostic starts each app in a disposable offscreen process. It is not a
sandbox and does not claim to verify real desktop, codec or hardware behavior.
"""
import os
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
import time

from .app_catalog import CATALOG

MAX_OUTPUT = 64 * 1024
DEFAULT_TIMEOUT = 20
MAX_TIMEOUT = 60


def isolated_environment(directory, env=None):
    directory = Path(directory)
    result = dict(os.environ if env is None else env)
    session_keys = {'DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS',
                    'DBUS_STARTER_ADDRESS', 'DBUS_STARTER_BUS_TYPE', 'SESSION_MANAGER',
                    'PULSE_SERVER', 'PIPEWIRE_REMOTE', 'PIPEWIRE_RUNTIME_DIR',
                    'XDG_CONFIG_DIRS', 'XDG_CURRENT_DESKTOP', 'XDG_SESSION_ID'}
    for key in tuple(result):
        if key in session_keys or key.startswith(('QT_', 'QML_', 'QML2_', 'QSG_')):
            result.pop(key)
    for key, name in (('HOME', 'home'), ('XDG_DATA_HOME', 'data'),
                      ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache'),
                      ('XDG_STATE_HOME', 'state'), ('XDG_RUNTIME_DIR', 'runtime')):
        path = directory / name
        path.mkdir(mode=0o700)
        result[key] = str(path)
    result.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
    return result


def _plain_output(raw):
    return ''.join(c if c.isprintable() or c in '\n\t' else '\uFFFD'
                   for c in raw.decode('utf-8', errors='replace'))


def _clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _stop(process):
    # Even a descendant retaining the inherited pipe must not keep this
    # diagnostic waiting. This is process-group cleanup, not a sandbox.
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def _wait_for_exit(process, deadline):
    # Observe exit without reaping the group leader. Its PID cannot be reused
    # before we kill any surviving members and then reap it via Popen.wait().
    while True:
        remaining = deadline - _clock()
        if remaining <= 0:
            return False
        if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
            return True
        time.sleep(min(0.02, remaining))


def run_command(argv, *, cwd, env, timeout=DEFAULT_TIMEOUT):
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise ValueError('invalid diagnostic timeout')
    raw = bytearray()
    start = _clock()
    deadline = start + timeout
    process = None
    status = 'launch-error'
    code = None
    try:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   start_new_session=True, bufsize=0)
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - _clock()
                if remaining <= 0:
                    status = 'timeout'
                    _stop(process)
                    break
                # Recheck the suspend-aware deadline even on a silent pipe.
                if not selector.select(min(remaining, 0.25)):
                    continue
                if _clock() >= deadline:
                    continue
                chunk = os.read(process.stdout.fileno(), min(4096, MAX_OUTPUT + 1 - len(raw)))
                if not chunk:
                    if _wait_for_exit(process, deadline):
                        _stop(process)
                        code = process.returncode
                        status = 'ok' if code == 0 else 'failed'
                    else:
                        status = 'timeout'
                        _stop(process)
                    break
                raw.extend(chunk)
                if len(raw) > MAX_OUTPUT:
                    del raw[MAX_OUTPUT:]
                    status = 'output-limit'
                    _stop(process)
                    break
        if code is None:
            code = process.returncode
    except OSError as error:
        if process is not None:
            _stop(process)
            code = process.returncode
        raw.extend(str(error).encode('utf-8', errors='replace')[:max(0, MAX_OUTPUT - len(raw))])
    finally:
        if process is not None:
            # Includes interruption or unexpected pipe/selector failure.
            if process.returncode is None:
                _stop(process)
            process.stdout.close()
    return dict(status=status, returncode=code, output=_plain_output(raw),
                elapsed_ms=round((_clock() - start) * 1000))


def check_app(repo, python, app_id, timeout=DEFAULT_TIMEOUT):
    if app_id not in CATALOG:
        raise ValueError('unknown app')
    # A fresh environment per app prevents one failing app from altering the
    # next app's settings, clipboard history or local database.
    start = _clock()
    try:
        with tempfile.TemporaryDirectory(prefix='mallow-app-diagnostic-') as tmp:
            env = isolated_environment(tmp)
            result = run_command([str(python), '-E', '-s', '-B', '-m', 'apps.native',
                                  app_id, '--check-runtime'], cwd=repo, env=env, timeout=timeout)
    except OSError as error:
        result = dict(status='isolation-error', returncode=None,
                      output=_plain_output(str(error).encode('utf-8', errors='replace')[:MAX_OUTPUT]),
                      elapsed_ms=round((_clock() - start) * 1000))
    if result['status'] == 'ok' and 'runtime check: ok' not in result['output'].splitlines():
        result['status'] = 'missing-success-marker'
    return dict(app=app_id, **result)
