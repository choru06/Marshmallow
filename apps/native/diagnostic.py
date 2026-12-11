"""Bounded offscreen runtime checks for the built-in Linux applications."""
import argparse
import errno
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import tempfile
import time

# These IDs have built-in hosts and QML in this stack. Keep selection static:
# neither listing nor selecting an app imports Qt, a host or a user registry.
SUPPORTED_APPS = (
    'calculator', 'notes', 'processes', 'files', 'compat', 'calendar',
    'tasks', 'video', 'music', 'reader', 'archive', 'reference', 'clipboard', 'disk', 'photos', 'pdf', 'fonts',
)
MAX_OUTPUT = 64 * 1024
DEFAULT_TIMEOUT = 20
MAX_TIMEOUT = 60
POLL_INTERVAL = 0.05
REAP_TIMEOUT = 0.25
SUCCESS_MARKER = 'runtime check: ok'


def isolated_environment(directory, env=None):
    directory = Path(directory)
    inherited = os.environ if env is None else env
    result = {key: value for key, value in inherited.items()
              if key in ('LANG', 'LANGUAGE') or key.startswith('LC_')}
    for key, name in (('HOME', 'home'), ('XDG_DATA_HOME', 'data'),
                      ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache'),
                      ('XDG_STATE_HOME', 'state'), ('XDG_RUNTIME_DIR', 'runtime'),
                      ('TMPDIR', 'tmp')):
        path = directory / name
        path.mkdir(mode=0o700)
        result[key] = str(path)
    result.update(
        PATH=str(directory / 'bin'),
        XDG_CONFIG_DIRS=result['XDG_CONFIG_HOME'],
        XDG_DATA_DIRS=result['XDG_DATA_HOME'],
        DBUS_SYSTEM_BUS_ADDRESS=f"unix:path={directory / 'system-bus'}",
        PULSE_SERVER=f"unix:{directory / 'pulse'}",
        QT_QPA_PLATFORM='offscreen',
        QT_QUICK_BACKEND='software',
    )
    return result


def _plain_output(raw):
    return ''.join(c if c.isprintable() or c in '\n\t' else '\uFFFD'
                   for c in raw.decode('utf-8', errors='replace'))


def _clock():
    clock_id = getattr(time, 'CLOCK_BOOTTIME', None)
    if clock_id is not None:
        try:
            return time.clock_gettime(clock_id)
        except OSError as error:
            if error.errno not in (errno.EINVAL, errno.ENOSYS):
                raise
    return time.monotonic()


def _stop(process):
    # The leader is still unreaped, so its PID cannot be reused as a PGID.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    # SIGKILL can remain pending during uninterruptible kernel I/O.
    # Keep the diagnostic bounded and report an unreaped leader explicitly.
    try:
        process.wait(timeout=REAP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False
    return True


def _capture(process, deadline, raw):
    pipe = process.stdout
    os.set_blocking(pipe.fileno(), False)
    with selectors.DefaultSelector() as selector:
        selector.register(pipe, selectors.EVENT_READ)
        while (remaining := deadline - _clock()) > 0:
            if process.returncode is None and os.waitid(
                    os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                # A quiet descendant can keep stdout open after the leader
                # exits. Kill the group now, then drain the leader's output.
                if not _stop(process):
                    return 'cleanup-timeout'
            if process.returncode is None and not selector.select(min(remaining, POLL_INTERVAL)):
                continue
            if _clock() >= deadline:
                break
            if pipe is not None:
                try:
                    chunk = os.read(pipe.fileno(), min(4096, MAX_OUTPUT + 1 - len(raw)))
                except BlockingIOError:
                    if process.returncode is None:
                        continue
                    chunk = b''
                if chunk:
                    raw.extend(chunk)
                    if len(raw) > MAX_OUTPUT:
                        del raw[MAX_OUTPUT:]
                        return 'output-limit'
                    continue
                selector.unregister(pipe)
                pipe = None
            if process.returncode is not None:
                return 'ok' if process.returncode == 0 else 'failed'
    return 'timeout'


def run_command(argv, *, cwd, env, timeout=DEFAULT_TIMEOUT):
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise ValueError('invalid diagnostic timeout')
    raw = bytearray()
    start = _clock()
    process = None
    status = 'launch-error'
    try:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   start_new_session=True, bufsize=0)
        status = _capture(process, start + timeout, raw)
    except OSError as error:
        raw.extend(str(error).encode('utf-8', errors='replace')[:MAX_OUTPUT - len(raw)])
    finally:
        if process is not None:
            try:
                if process.returncode is None and status != 'cleanup-timeout':
                    if not _stop(process):
                        status = 'cleanup-timeout'
            finally:
                process.stdout.close()
    return dict(status=status, returncode=None if process is None else process.returncode,
                output=_plain_output(raw), elapsed_ms=round((_clock() - start) * 1000))


def _probe(app_id):
    if app_id not in SUPPORTED_APPS:
        raise ValueError('unknown diagnostic app')
    from .__main__ import main as native_main
    return native_main([app_id, '--check-runtime'], diagnostic=True)


def check_app(repo, python, app_id, timeout=DEFAULT_TIMEOUT):
    if app_id not in SUPPORTED_APPS:
        raise ValueError('unknown diagnostic app')
    start = _clock()
    try:
        with tempfile.TemporaryDirectory(prefix='mallow-app-diagnostic-') as tmp:
            env = isolated_environment(tmp)
            argv = [str(python), '-E', '-s', '-B', '-c',
                    'from apps.native.diagnostic import _probe; '
                    'import sys; sys.exit(_probe(sys.argv[1]))', app_id]
            result = run_command(argv, cwd=repo, env=env, timeout=timeout)
    except OSError as error:
        result = dict(status='isolation-error', returncode=None,
                      output=_plain_output(str(error).encode('utf-8', errors='replace')[:MAX_OUTPUT]),
                      elapsed_ms=round((_clock() - start) * 1000))
    if result['status'] == 'ok' and SUCCESS_MARKER not in result['output'].splitlines():
        result['status'] = 'missing-success-marker'
    return dict(app=app_id, **result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('app', nargs='?', choices=(*SUPPORTED_APPS, 'all'))
    parser.add_argument('--list', action='store_true', help='list supported built-in apps')
    parser.add_argument('--timeout', type=int, choices=range(1, MAX_TIMEOUT + 1),
                        metavar=f'1..{MAX_TIMEOUT}', help=f'per-app seconds (default {DEFAULT_TIMEOUT})')
    parser.add_argument('--json', action='store_true', help='print a versioned JSON report')
    args = parser.parse_args(argv)
    report = {'format': 'marshmallow-native-diagnostic', 'version': 1, 'mode': 'offscreen'}
    if args.list:
        if args.app is not None or args.timeout is not None:
            parser.error('--list requires no app or timeout')
        if args.json:
            print(json.dumps(dict(report, apps=SUPPORTED_APPS), ensure_ascii=False))
        else:
            print('\n'.join(SUPPORTED_APPS))
        return 0
    if args.app is None:
        parser.error('choose an app, all, or --list')
    if not sys.platform.startswith('linux'):
        parser.error('runtime diagnostics require Linux')
    app_ids = SUPPORTED_APPS if args.app == 'all' else (args.app,)
    repo = Path(__file__).resolve().parents[2]
    results = []
    for app_id in app_ids:
        row = check_app(repo, sys.executable, app_id, args.timeout or DEFAULT_TIMEOUT)
        results.append(row)
        if not args.json:
            print(f"{app_id}: {row['status']} ({row['elapsed_ms']}ms)", flush=True)
            if row['status'] != 'ok' and row['output']:
                print(row['output'].rstrip(), flush=True)
    if args.json:
        print(json.dumps(dict(report, results=results), ensure_ascii=False))
    return int(any(row['status'] != 'ok' for row in results))


if __name__ == '__main__':
    sys.exit(main())
