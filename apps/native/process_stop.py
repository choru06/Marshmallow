"""Explicit, one-shot SIGTERM via a pinned Linux pidfd; never kill(pid)."""
import os
import select
import signal
import time
from pathlib import Path

from .processes import MAX_STAT, parse_stat

MAX_STATUS = 32768
LEASE_SECONDS = 30
PROTECTED = frozenset({
    'systemd', 'dbus-daemon', 'dbus-broker', 'dbus-broker-lau', 'pipewire',
    'pipewire-pulse', 'wireplumber', 'hyprland', 'niri', 'kwin_wayland',
    'labwc', 'wayfire', 'quickshell', 'qs', 'swaylock', 'polkitd',
    'xdg-desktop-por', 'marshmallow-dae', 'sddm', 'gdm', 'greetd',
    # Linux comm truncates executable names to 15 bytes. Protect the native
    # compositor by its observed name as well as the full executable name.
    'marshmallow-com', 'marshmallow-compositor',
})


def supported():
    return (hasattr(os, 'pidfd_open') and hasattr(signal, 'pidfd_send_signal')
            and hasattr(time, 'CLOCK_BOOTTIME') and hasattr(time, 'clock_gettime'))


def _caller_uid():
    uid = os.getuid()
    return uid if uid == os.geteuid() and uid != 0 else -1


def eligible(row, uid, ancestors):
    return (uid > 0 and row['uid'] == uid and row['pid'] > 1
            and row['pid'] not in ancestors and row['state'] not in ('Z', 'X', 'x')
            and row['name'].casefold() not in PROTECTED)


def _bounded_read(directory, name, limit):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                 dir_fd=directory)
    try:
        with os.fdopen(fd, 'rb', closefd=False) as source:
            raw = source.read(limit + 1)
    finally:
        os.close(fd)
    if len(raw) > limit:
        raise ValueError('oversized proc data')
    return raw.decode('utf-8', errors='replace')


def read_identity(pid):
    if type(pid) is not int or not 0 < pid <= 2**31 - 1:
        raise ValueError('invalid pid')
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(Path('/proc') / str(pid), flags)
    try:
        owner = os.fstat(directory)
        row = parse_stat(_bounded_read(directory, 'stat', MAX_STAT), pid,
                         os.sysconf('SC_PAGE_SIZE'), include_cpu=True)
        status = _bounded_read(directory, 'status', MAX_STATUS)
        uid_lines = [line.split()[1:] for line in status.splitlines() if line.startswith('Uid:')]
        if len(uid_lines) != 1 or len(uid_lines[0]) != 4:
            raise ValueError('invalid uid')
        uids = [int(value) for value in uid_lines[0]]
        uid = owner.st_uid if all(value == owner.st_uid for value in uids) else -1
        if os.fstat(directory).st_uid != owner.st_uid:
            raise ValueError('owner changed')
        return dict(row, uid=uid, device=owner.st_dev, inode=owner.st_ino)
    finally:
        os.close(directory)


def _ancestors():
    pid, seen = os.getpid(), set()
    while pid > 1:
        if pid in seen or len(seen) >= 128:
            raise ValueError('invalid ancestry')
        seen.add(pid)
        pid = read_identity(pid)['parentPid']
    return seen | {1}


def _open_pidfd(pid):
    if os.readlink('/proc/self') != str(os.getpid()):
        raise ValueError('proc namespace mismatch')
    return os.pidfd_open(pid, 0)


def _exited(fd):
    poller = select.poll()
    poller.register(fd, select.POLLIN)
    return bool(poller.poll(0))


def _send_term(fd):
    signal.pidfd_send_signal(fd, signal.SIGTERM)


def _close(fd):
    os.close(fd)


def _same(a, b):
    return all(a[key] == b[key] for key in ('pid', 'uid', 'startTicks', 'device', 'inode', 'name'))


def _lease_clock():
    # A confirmation lease expires while the user cannot interact (suspend),
    # but is independent of wall-clock adjustments.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class StopRequest:
    def __init__(self, fd, identity):
        self._fd = fd
        self._identity = dict(identity)
        self._deadline = _lease_clock() + LEASE_SECONDS

    @classmethod
    def prepare(cls, identity):
        uid = _caller_uid()
        if not supported() or not eligible(identity, uid, _ancestors() if uid > 0 else set()):
            raise ValueError('unsupported or protected target')
        fd = _open_pidfd(identity['pid'])
        try:
            current = read_identity(identity['pid'])
            if _exited(fd) or not _same(identity, current) or not eligible(current, uid, _ancestors()):
                raise ValueError('target changed')
            return cls(fd, current)
        except BaseException:
            _close(fd)
            raise

    def cancel(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            _close(fd)

    def confirm(self):
        if self._fd is None:
            return 'expired'
        try:
            if _lease_clock() >= self._deadline:
                return 'expired'
            if _exited(self._fd):
                return 'exited'
            current = read_identity(self._identity['pid'])
            if not _same(self._identity, current) or not eligible(current, _caller_uid(), _ancestors()):
                return 'changed'
            if _exited(self._fd):
                return 'exited'
            # Revalidation itself may have consumed the remaining lease.
            if _lease_clock() >= self._deadline:
                return 'expired'
            _send_term(self._fd)
            return 'sent'
        except ProcessLookupError:
            return 'exited'
        except (OSError, ValueError):
            return 'failed'
        finally:
            self.cancel()
