"""Supplement Qt directory watches with Linux close-write and metadata notifications."""
import ctypes
import os
import struct

_ATTRIB = 0x00000004
_CLOSE_WRITE = 0x00000008
_DELETE_SELF = 0x00000400
_MOVE_SELF = 0x00000800
_UNMOUNT = 0x00002000
_Q_OVERFLOW = 0x00004000
_IGNORED = 0x00008000
_ONLYDIR = 0x01000000
_DONT_FOLLOW = 0x02000000
_ISDIR = 0x40000000
_EVENT = struct.Struct('=iIII')
_MASK = _ATTRIB | _CLOSE_WRITE | _DELETE_SELF | _MOVE_SELF | _ONLYDIR | _DONT_FOLLOW
_RETIRED = _DELETE_SELF | _MOVE_SELF | _UNMOUNT | _IGNORED


def classify_events(data, wd):
    """Return (dirty, retired) for a bounded batch; names are not needed."""
    dirty = retired = False
    offset = 0
    while offset < len(data):
        if len(data) - offset < _EVENT.size:
            raise ValueError('truncated inotify header')
        event_wd, mask, _, length = _EVENT.unpack_from(data, offset)
        offset += _EVENT.size + length
        if offset > len(data):
            raise ValueError('truncated inotify name')
        if mask & _Q_OVERFLOW:
            # A lost IN_IGNORED can leave a dead watch that still looks active.
            dirty = retired = True
        elif event_wd == wd:
            if mask & _RETIRED:
                dirty = retired = True
            elif mask & _ATTRIB or (mask & _CLOSE_WRITE and not mask & _ISDIR):
                dirty = True
    return dirty, retired


class DirectoryWriteWatch:
    """One nonblocking descriptor for direct children of the active folder."""
    def __init__(self, path):
        self.fd = -1
        libc = ctypes.CDLL(None, use_errno=True)
        init = libc.inotify_init1
        init.argtypes = [ctypes.c_int]
        init.restype = ctypes.c_int
        add = libc.inotify_add_watch
        add.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        add.restype = ctypes.c_int
        fd = init(os.O_NONBLOCK | os.O_CLOEXEC)
        if fd < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        self.fd = fd
        try:
            self.wd = add(fd, os.fsencode(path), _MASK)
            if self.wd < 0:
                error = ctypes.get_errno()
                raise OSError(error, os.strerror(error), path)
        except BaseException:
            self.close()
            raise

    def drain(self):
        # One read per event-loop activation. If more records remain, the
        # level-triggered socket notifier will wake again without polling.
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return False, False
        return classify_events(data, self.wd) if data else (True, True)

    def close(self):
        if self.fd >= 0:
            fd, self.fd = self.fd, -1
            os.close(fd)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __del__(self):
        self.close()
