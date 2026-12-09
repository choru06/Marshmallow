#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Guard repeated early standalone shell failures, without restarting or resetting settings."""
import argparse
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import socket
import stat
import subprocess
import sys
import time
import uuid

EARLY_SECONDS = 30
WINDOW_SECONDS = 120
LIMIT = 3
BUSY = 75
BLOCKED = 76
MAX_RECORD = 1024
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
STOP_CODES = {0, -signal.SIGHUP, -signal.SIGINT, -signal.SIGTERM, 129, 130, 143}


def session_key(display):
    path = Path(display)
    info = path.lstat()
    if not path.is_absolute() or not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError('expected a user-owned Wayland socket')
    # No socket path, environment, or process information in the record.
    identity = f'{info.st_dev}:{info.st_ino}:{info.st_ctime_ns}'.encode('ascii')
    return 'mm-start-' + hashlib.sha256(identity).hexdigest()[:32]


def _private(fd):
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('runtime directory must be private and user-owned')


@contextmanager
def session_directory(runtime, key, *, create=False):
    runtime = Path(runtime)
    if not runtime.is_absolute() or not re.fullmatch(r'mm-start-[0-9a-f]{32}', key):
        raise ValueError('invalid runtime path or session key')
    root = os.open(runtime, DIR_FLAGS)
    try:
        _private(root)
        if create:
            try:
                os.mkdir(key, mode=0o700, dir_fd=root)
            except FileExistsError:
                pass
        try:
            directory = os.open(key, DIR_FLAGS, dir_fd=root)
        except FileNotFoundError:
            if create:
                raise
            yield None
            return
        try:
            _private(directory)
            fcntl.flock(directory, (fcntl.LOCK_EX if create else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            yield directory
        finally:
            os.close(directory)
    finally:
        os.close(root)


@contextmanager
def settings_lock(runtime, *, exclusive):
    """Coordinate offline settings writes with all guarded shell sessions."""
    runtime = Path(runtime)
    if not runtime.is_absolute():
        raise ValueError('runtime directory must be absolute')
    root = os.open(runtime, DIR_FLAGS)
    try:
        _private(root)
        try:
            os.mkdir('mm-settings-session', mode=0o700, dir_fd=root)
        except FileExistsError:
            pass
        fd = os.open('mm-settings-session', DIR_FLAGS, dir_fd=root)
        try:
            _private(fd)
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)
    finally:
        os.close(root)


def boot_id():
    # /proc exposes the kernel's per-boot identity. Unlike clock values, this
    # distinguishes restored state in a persistent XDG_RUNTIME_DIR after reboot.
    value = Path('/proc/sys/kernel/random/boot_id').read_text(encoding='ascii').strip()
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', value):
        raise ValueError('invalid kernel boot identity')
    return value


def _now():
    # CLOCK_MONOTONIC pauses during suspend. A stale crash-loop block should
    # expire while the computer is asleep, just as it does while awake.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def recent(failures, now):
    if (not isinstance(failures, list) or len(failures) > LIMIT or
            any(type(x) not in (int, float) or not math.isfinite(x) or not 0 <= x <= now for x in failures) or
            failures != sorted(failures)):
        raise ValueError('invalid startup failure record')
    return [x for x in failures if now - x <= WINDOW_SECONDS]


def record_outcome(failures, start, end, code, interrupted):
    if interrupted or code in STOP_CODES or end - start > EARLY_SECONDS:
        return []
    return (recent(failures, end) + [end])[-LIMIT:]


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate startup failure record field')
        result[key] = value
    return result


def _load(directory, now):
    try:
        fd = os.open('state.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    except FileNotFoundError:
        return []
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                info.st_mode & 0o077 or info.st_size > MAX_RECORD):
            raise ValueError('unsafe startup failure record')
        raw = stream.read(MAX_RECORD + 1)
    if len(raw) > MAX_RECORD:
        raise ValueError('oversized startup failure record')
    value = json.loads(raw, object_pairs_hook=_unique_fields)
    if not isinstance(value, dict) or type(value.get('version')) is not int:
        raise ValueError('invalid startup failure record')
    if value['version'] == 1 and set(value) == {'version', 'failures'}:
        # Existing records use CLOCK_MONOTONIC, not CLOCK_BOOTTIME. Convert
        # their still-recent timestamps into the new epoch on first read.
        # If the old clock has restarted, future legacy timestamps are valid
        # stale history, not grounds to prevent the session from launching.
        legacy_now = time.monotonic()
        recent(value['failures'], float('inf'))  # validate shape and ordering
        if any(timestamp > legacy_now for timestamp in value['failures']):
            return []
        return [now - legacy_now + stamp for stamp in recent(value['failures'], legacy_now)]
    if value['version'] != 2 or set(value) != {'version', 'boot', 'failures'} or not isinstance(value['boot'], str):
        raise ValueError('invalid startup failure record')
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', value['boot']):
        raise ValueError('invalid startup failure record')
    recent(value['failures'], float('inf'))  # validate before ignoring other boots
    if value['boot'] != boot_id():
        return []
    return recent(value['failures'], now)


def _save(directory, failures):
    name = '.state-' + uuid.uuid4().hex
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(json.dumps({'version': 2, 'boot': boot_id(), 'failures': failures}).encode('ascii'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, 'state.json', src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(name, dir_fd=directory)
        except FileNotFoundError:
            pass


def status(runtime, key):
    try:
        with session_directory(runtime, key) as directory:
            if directory is None:
                return 'ready', 0
            failures = _load(directory, _now())
            return ('blocked' if len(failures) >= LIMIT else 'ready', len(failures))
    except BlockingIOError:
        return 'active', None


def _child(command):
    stopping = False
    child = None
    sent = False

    def stop(_sig, _frame):
        nonlocal stopping
        stopping = True

    # Reuse the supervisor's signal wakeup pattern. A pending SIGCHLD or
    # stop signal wakes the selector even if it arrived just before select().
    # Preserve the inherited signal mask. Prefer pidfd to periodic polling
    # when a launcher blocks SIGCHLD.
    timeout = 0.2 if signal.SIGCHLD in signal.pthread_sigmask(signal.SIG_BLOCK, []) else None
    with ExitStack() as stack:
        selector = stack.enter_context(selectors.DefaultSelector())
        reader, writer = socket.socketpair()
        stack.enter_context(reader)
        stack.enter_context(writer)
        reader.setblocking(False)
        writer.setblocking(False)
        selector.register(reader, selectors.EVENT_READ)
        old_fd = signal.set_wakeup_fd(writer.fileno(), warn_on_full_buffer=False)
        stack.callback(signal.set_wakeup_fd, old_fd)
        for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGCHLD):
            handler = (lambda _sig, _frame: None) if sig == signal.SIGCHLD else stop
            stack.callback(signal.signal, sig, signal.signal(sig, handler))
        try:
            if stopping:
                return 143, True
            child = subprocess.Popen(command)
            if timeout is not None:
                # pidfd becomes readable even if the child already exited;
                # no signal-mask change and no PID-based signal dispatch.
                try:
                    pidfd = os.pidfd_open(child.pid)
                except (AttributeError, OSError):
                    pass
                else:
                    try:
                        selector.register(pidfd, selectors.EVENT_READ)
                    except OSError:
                        os.close(pidfd)
                    else:
                        stack.callback(os.close, pidfd)
                        timeout = None
            while True:
                code = child.poll()
                if code is not None:
                    return code, stopping
                if stopping and not sent:
                    child.terminate()
                    sent = True
                    # A child may already have exited during terminate().
                    continue
                if any(key.fileobj is reader for key, _ in selector.select(timeout)):
                    # Bounded drain; remaining bytes wake the next wait.
                    reader.recv(4096)
        finally:
            if child is not None and child.poll() is None:
                if not sent:
                    child.terminate()
                child.wait()


def run(runtime, key, command, *, retry=False):
    try:
        with settings_lock(runtime, exclusive=False), session_directory(runtime, key, create=True) as directory:
            start = _now()
            failures = _load(directory, start)
            if len(failures) >= LIMIT and not retry:
                print('셸 시작 실패가 반복되었습니다. --safe-mode로 점검하고 --retry로 한 번 다시 실행하세요.', file=sys.stderr)
                return BLOCKED
            code, interrupted = _child(command)
            failures = record_outcome(failures, start, _now(), code, interrupted)
            _save(directory, failures)
            if len(failures) >= LIMIT:
                print('반복 시작 실패를 감지했습니다. 다음 일반 시작을 제한합니다.', file=sys.stderr)
            return code if code >= 0 else 128 - code
    except BlockingIOError:
        print('이 Wayland 세션의 셸 실행 또는 점검이 이미 진행 중입니다.', file=sys.stderr)
        return BUSY


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('run', 'retry', 'status'))
    parser.add_argument('display', type=Path)
    args = parser.parse_args(argv)
    try:
        runtime = os.environ.get('XDG_RUNTIME_DIR', '')
        if not Path(runtime).is_absolute():
            raise ValueError('XDG_RUNTIME_DIR must be absolute')
        key = session_key(args.display)
        if args.action == 'status':
            state, count = status(runtime, key)
            print(json.dumps({'state': state, 'earlyFailures': count, 'limit': LIMIT}))
            return 0
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ValueError('run as the ordinary desktop user')
        command = ['/bin/sh', str(Path(__file__).resolve().parents[1] / 'start.sh'), '--run']
        return run(runtime, key, command, retry=args.action == 'retry')
    except (OSError, ValueError, OverflowError) as error:
        print('셸 시작 보호 상태를 확인할 수 없습니다. 설정을 변경하지 않았습니다: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
