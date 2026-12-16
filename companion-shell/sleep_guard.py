# SPDX-License-Identifier: MIT
"""Opt-in logind before-sleep integration for managed non-KWin sessions.

swayidle owns the delay inhibitor and re-arms it on resume. Never request
sleep or unlock, and never terminate a possibly active screen locker.
"""
from contextlib import ExitStack, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

import bridge
from standalone import compositor_ipc

LOGIN1 = 'org.freedesktop.login1'
MANAGER = LOGIN1 + '.Manager'
SESSION = LOGIN1 + '.Session'
LOGIN_PATH = '/org/freedesktop/login1'
BUDGET = 3.0
BACKENDS = ('wayfire', 'labwc', 'hyprland', 'niri', 'marshmallow')
SHELL = Path(__file__).resolve().parent / 'shell.qml'


def enabled(env):
    return (env.get('MARSHMALLOW_STANDALONE') == '1'
            and env.get('MARSHMALLOW_SLEEP_GUARD') == '1'
            and env.get('MARSHMALLOW_COMPOSITOR') in BACKENDS
            and env.get('MARSHMALLOW_LOCKER', '') in ('', 'swaylock')
            and bool(env.get('WAYLAND_DISPLAY'))
            and bool(env.get('MARSHMALLOW_SESSION_CONTROL')))


def deadline_clock():
    # Linux CLOCK_BOOTTIME includes time spent suspended.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def scalar(args, signature, deadline):
    remaining = deadline - deadline_clock()
    if remaining <= 0:
        raise ValueError('Session query deadline expired')
    result = subprocess.run(['busctl', '--system', '--auto-start=no', '--json=short', *args],
                            check=True, capture_output=True, text=True,
                            timeout=min(0.4, remaining), env={**os.environ, 'LC_ALL': 'C'})
    if deadline_clock() >= deadline:
        raise ValueError('Session query deadline expired')
    record = json.loads(result.stdout)
    if not isinstance(record, dict) or record.get('type') != signature:
        raise ValueError('Unexpected logind reply')
    value = record.get('data')
    if isinstance(value, list):
        if len(value) != 1:
            raise ValueError('Unexpected logind arguments')
        value = value[0]
    return value


def active_session(deadline):
    owner_call = ['call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
                  'org.freedesktop.DBus', 'GetNameOwner', 's', LOGIN1]
    try:
        owner = scalar(owner_call, 's', deadline)
        if not isinstance(owner, str) or not re.fullmatch(r':[0-9]+\.[0-9]+', owner):
            return None
        path = scalar(['call', owner, LOGIN_PATH, MANAGER, 'GetSessionByPID', 'u', str(os.getpid())], 'o', deadline)
        if not isinstance(path, str) or not re.fullmatch(r'/org/freedesktop/login1/session/[A-Za-z0-9_]+', path):
            return None
        for key, expected in (('Active', True), ('Remote', False)):
            if scalar(['get-property', owner, path, SESSION, key], 'b', deadline) is not expected:
                return None
        if scalar(owner_call, 's', deadline) != owner:
            return None
        return (owner, path) if deadline_clock() < deadline else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def watcher_command(executable, python, helper):
    # swayidle executes event commands through a shell. Only fixed arguments
    # and quoted absolute executable paths belong in that command.
    events = ['before-sleep']
    if os.environ.get('MARSHMALLOW_COMPOSITOR') == 'marshmallow':
        events.append('after-resume')
    command = [executable, '-C', '/dev/null', '-w']
    for event in events:
        command.extend([event, shlex.join([python, '-B', helper, event])])
    return command


@contextmanager
def _guard_lock(path, *, reserve_directory):
    path = Path(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(path.parent, flags)
    try:
        def check_directory():
            opened = os.fstat(directory)
            named = path.parent.lstat()
            if (not stat.S_ISDIR(named.st_mode) or not os.path.samestat(opened, named)
                    or opened.st_uid != os.getuid() or opened.st_mode & 0o077
                    or named.st_uid != os.getuid() or named.st_mode & 0o077):
                raise ValueError('Invalid guard directory')

        check_directory()
        if reserve_directory:
            # Keep the session directory locked for the watcher's entire lifetime.
            # A removed/replaced lock file must not admit a second watcher.
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check_directory()
        # Watchers share their file with older and native instances. Sleep
        # callbacks instead share the transaction file with explicit Suspend.
        fd = os.open(path.name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                     0o600, dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
                raise ValueError('Invalid guard lock')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check_directory()
            named = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            if (not os.path.samestat(os.fstat(fd), named) or not stat.S_ISREG(named.st_mode)
                    or named.st_uid != os.getuid() or named.st_nlink != 1 or named.st_mode & 0o077):
                raise ValueError('Invalid guard lock')
            yield
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def singleton(path):
    return _guard_lock(path, reserve_directory=True)


def suspend_guard(path):
    # The event runs while its own watcher still reserves the directory.
    return _guard_lock(path, reserve_directory=False)


def lock_before_deadline(executable, deadline, *, validate=None):
    if deadline_clock() >= deadline:
        return False
    try:
        # An anonymous file avoids SIGPIPE if readiness arrives after timeout.
        # Ignore config to prevent daemonization or an overridden ready FD.
        with tempfile.TemporaryFile() as ready:
            fd = ready.fileno()
            if deadline_clock() >= deadline:
                return False
            child = subprocess.Popen([executable, '--config', '/dev/null', '--ready-fd', str(fd),
                                      '--color', 'f9eef1', '--ring-color', 'a64368'],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(fd,))
            while deadline_clock() < deadline and child.poll() is None:
                data = os.pread(fd, 2, 0)
                if data:
                    return (data == b'\n' and deadline_clock() < deadline
                            and (validate is None or validate())
                            and child.poll() is None and deadline_clock() < deadline)
                time.sleep(min(.05, max(0, deadline - deadline_clock())))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    # A late lock may already be active. Never terminate it to recover.
    return False


def shell_ipc(method, deadline):
    """One read of the shell's lock IPC (shell.qml lockForSleep/lockState)."""
    remaining = deadline - deadline_clock()
    if remaining <= 0:
        return ''
    result = subprocess.run(['qs', 'ipc', '--path', str(SHELL), 'call', 'marshmallow', method],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            timeout=min(1.0, remaining))
    return result.stdout.strip() if result.returncode == 0 else ''


def native_lock_before_deadline(deadline, *, observe_only=False):
    """Lock with the shell's Marshmallow lock when it is the chosen provider.

    Returns None when it is not (swaylock keeps the request), otherwise
    whether the compositor confirmed the lock (WlSessionLock.secure) in time.
    A pending native lock is never raced with a second locker.
    """
    if deadline_clock() >= deadline:
        return False
    uncertain = False
    try:
        state = shell_ipc('lockState' if observe_only else 'lockForSleep', deadline)
    except subprocess.TimeoutExpired:
        # The request may already have reached the native locker. Observe
        # its state instead of immediately starting a competing locker.
        uncertain = True
        state = 'pending'
    except (OSError, ValueError, subprocess.SubprocessError):
        state = ''
    if deadline_clock() >= deadline:
        return False
    if state not in ('secure', 'pending'):
        return None
    # Once the native locker accepted the request, a failed observation is
    # not evidence that it stopped. Retry only the read, never another locker.
    while state == 'pending' and deadline_clock() < deadline:
        time.sleep(min(.05, max(0, deadline - deadline_clock())))
        if deadline_clock() >= deadline:
            break
        try:
            # An empty reply also means the observation was unavailable.
            observed = shell_ipc('lockState', deadline)
            if uncertain:
                if observed == 'unavailable':
                    return None if deadline_clock() < deadline else False
                if observed not in ('secure', 'pending'):
                    continue
                uncertain = False
            # Unknown/empty observations do not settle an accepted request.
            if observed in ('secure', 'pending', 'unlocked', 'unavailable'):
                state = observed
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return state == 'secure' and deadline_clock() < deadline


def compositor_locked(deadline):
    """True includes pending locks. Only a matching display may authorize a resume retry."""
    remaining = deadline - deadline_clock()
    if remaining <= 0:
        return None
    reply = compositor_ipc.status(timeout=min(.35, remaining))
    if (deadline_clock() >= deadline or reply.get('ok') is not True
            or reply.get('socket') != os.environ['WAYLAND_DISPLAY']
            or type(reply.get('locked')) is not bool):
        return None
    return reply['locked']


def marshmallow_lock(expected, deadline, resumed):
    def still_current():
        return (deadline_clock() < deadline and bridge.managed_session_request('probe')
                and active_session(deadline) == expected and deadline_clock() < deadline)

    # The shell and Rust session helper hold this same lock through Suspend.
    # A concurrent callback may observe a live lock but must not compete for it.
    with ExitStack() as stack:
        try:
            stack.enter_context(suspend_guard(Path(os.environ['MARSHMALLOW_SESSION_CONTROL']).parent / 'suspend.lock'))
        except BlockingIOError:
            observe_only = True
        else:
            locked = compositor_locked(deadline)
            observe_only = locked is True or (resumed and locked is not False)
        native = native_lock_before_deadline(deadline, observe_only=observe_only)
        if native is True:
            return (still_current() and shell_ipc('lockState', deadline) == 'secure'
                    and compositor_locked(deadline) is True and deadline_clock() < deadline)
        if native is False or observe_only or deadline_clock() >= deadline:
            return False
        # Another locker could have arrived while the shell was answering.
        executable = shutil.which('swaylock')
        if not executable or compositor_locked(deadline) is not False:
            return False
        return lock_before_deadline(executable, deadline, validate=still_current)


def before_sleep(expected, *, resumed=False):
    deadline = deadline_clock() + BUDGET
    if not enabled(os.environ) or not bridge.managed_session_request('probe'):
        return False
    if not expected or active_session(deadline) != expected or deadline_clock() >= deadline:
        return False
    if os.environ.get('MARSHMALLOW_COMPOSITOR') == 'marshmallow':
        return marshmallow_lock(expected, deadline, resumed)
    if resumed:
        return False
    native = native_lock_before_deadline(deadline)
    if native is not None:
        return native
    if deadline_clock() >= deadline:
        return False
    executable = shutil.which('swaylock')
    return bool(executable and deadline_clock() < deadline and lock_before_deadline(executable, deadline))


def stop_watcher(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            # Only the watcher PID, not its process group or the locker.
            child.kill()
            child.wait(timeout=2)


def wait_watcher(child, parent, stopping):
    """Wait for shutdown/parent exit (True) or unexpected watcher exit (False)."""
    with ExitStack() as stack:
        try:
            parent_fd = os.pidfd_open(parent)
            stack.callback(os.close, parent_fd)
            child_fd = os.pidfd_open(child.pid)
            stack.callback(os.close, child_fd)
            read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
            stack.callback(os.close, read_fd)
            stack.callback(os.close, write_fd)
            poller = select.poll()
            for fd in (parent_fd, child_fd, read_fd):
                poller.register(fd, select.POLLIN)
            # The existing signal handlers set stopping. The wakeup pipe
            # also breaks a blocking poll if a signal arrives just before it.
            previous_fd = signal.set_wakeup_fd(write_fd, warn_on_full_buffer=False)
            stack.callback(signal.set_wakeup_fd, previous_fd)
        except (AttributeError, OSError, ValueError):
            # Older Python/Linux or a restricted pidfd syscall: keep the
            # original polling behavior, after releasing partial setup.
            pass
        else:
            # Recheck the parent after opening its pidfd (it may have exited
            # during setup) and before entering the unbounded kernel wait.
            while not stopping() and os.getppid() == parent and child.poll() is None:
                events = dict(poller.poll())
                if stopping() or os.getppid() != parent or parent_fd in events:
                    return True
                if child_fd in events:
                    return False
                if read_fd in events:
                    try:
                        os.read(read_fd, 4096)
                    except BlockingIOError:
                        pass
            return stopping() or os.getppid() != parent
    while not stopping() and os.getppid() == parent and child.poll() is None:
        time.sleep(.1)
    return stopping() or os.getppid() != parent


def watch():
    if not enabled(os.environ) or not bridge.managed_session_request('probe'):
        return 1
    context = active_session(deadline_clock() + BUDGET)
    idle = shutil.which('swayidle')
    # swaylock, or the shell's own lock reached over `qs ipc`.
    if not context or not idle or not (shutil.which('swaylock') or shutil.which('qs')):
        return 1
    parent = os.getppid()
    if parent <= 1:
        return 1
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    old = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        with singleton(Path(os.environ['MARSHMALLOW_SESSION_CONTROL']).parent / 'sleep-guard.lock'):
            if stopping or os.getppid() != parent:
                return 0
            child = subprocess.Popen(watcher_command(idle, sys.executable, str(Path(__file__).resolve())),
                                     env={**os.environ, 'MARSHMALLOW_GUARD_OWNER': context[0],
                                          'MARSHMALLOW_GUARD_SESSION': context[1]},
                                     stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                return 0 if wait_watcher(child, parent, lambda: stopping) else 1
            finally:
                stop_watcher(child)
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


def main(args):
    if os.getuid() == 0:
        return 1
    try:
        if args == ['watch']:
            return watch()
        if args in (['before-sleep'], ['after-resume']):
            expected = (os.environ.get('MARSHMALLOW_GUARD_OWNER'), os.environ.get('MARSHMALLOW_GUARD_SESSION'))
            return 0 if before_sleep(expected, resumed=args == ['after-resume']) else 1
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return 1


if __name__ == '__main__':
    code = main(sys.argv[1:])
    if code:
        print('Marshmallow sleep guard: unavailable or lock not confirmed', file=sys.stderr, flush=True)
    raise SystemExit(code)
