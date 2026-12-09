#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Explicit, bounded operations on a saved recording; never scan the disk."""
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

from portal_record import recording_folder

NAME = re.compile(r'marshmallow-(?:[0-9]{8}-[0-9]{6}-[0-9a-f]{32}|native-[0-9]{1,20}-[0-9]{9}-[0-9]{1,10}-[0-9]{1,20})\.webm')
MAX_BYTES = 2 * 1024 * 1024 * 1024
MAGIC = b'\x1a\x45\xdf\xa3'


def allowed_folders():
    return {recording_folder(), (Path.home() / 'Videos/Recordings').resolve()}


def signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def validated(path):
    if (not isinstance(path, str) or len(path) > 4096 or not path.startswith('/')
            or any(ord(c) < 32 or ord(c) == 127 for c in path)
            or any(part in ('', '.', '..') for part in path.split('/')[1:])):
        raise ValueError('Invalid path')
    target = Path(path)
    if not NAME.fullmatch(target.name) or target.parent.name != 'Recordings' or target.parent not in allowed_folders():
        raise ValueError('Invalid recording location')
    directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Pin metadata without opening a device, FIFO or a symlink for I/O.
        pinned = os.open(target.name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
        try:
            info = os.fstat(pinned)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or info.st_mode & 0o7177 or not 4 < info.st_size <= MAX_BYTES):
                raise ValueError('Invalid recording')
            fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                def recheck():
                    current = os.stat(target.name, dir_fd=directory, follow_symlinks=False)
                    opened, actual = os.fstat(directory), target.parent.lstat()
                    if (signature(info) != signature(os.fstat(fd)) or signature(info) != signature(current)
                            or (opened.st_dev, opened.st_ino) != (actual.st_dev, actual.st_ino)):
                        raise ValueError('Recording changed')
                # Reject replacement before reading even the magic bytes.
                recheck()
                if os.pread(fd, 4, 0) != MAGIC:
                    raise ValueError('Invalid recording')
                recheck()
                yield fd, info, recheck
            finally:
                os.close(fd)
        finally:
            os.close(pinned)
    finally:
        os.close(directory)


def duration(fd):
    probe = shutil.which('ffprobe')
    if not probe:
        return None
    try:
        output = subprocess.run([probe, '-v', 'error', '-max_alloc', '67108864',
                                 '-probesize', '1048576', '-analyzeduration', '1000000',
                                 '-protocol_whitelist', 'file', '-f', 'matroska',
                                 '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1',
                                 f'/proc/self/fd/{fd}'], pass_fds=(fd,), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=3, check=True).stdout
        value = float(output.strip())
        return value if math.isfinite(value) and 0 < value <= 1801 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def inspect(path):
    with validated(path) as (fd, info, recheck):
        seconds = duration(fd)
        recheck()
        return {'path': path, 'bytes': info.st_size, 'duration': seconds}


def play(path):
    with validated(path) as (_fd, _info, recheck):
        opener = shutil.which('xdg-open')
        if not opener:
            raise ValueError('No default opener')
        recheck()
        # The external player reopens the path. This is not a pinned playback FD.
        process = subprocess.Popen([opener, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            if process.wait(timeout=0.3) != 0:
                raise ValueError('Playback request failed')
        except subprocess.TimeoutExpired:
            pass
        return {'path': path, 'requested': True}


def main(args):
    if len(args) != 2 or args[0] not in ('inspect', 'play'):
        raise ValueError('Invalid operation')
    return (inspect if args[0] == 'inspect' else play)(args[1])


if __name__ == '__main__':
    try:
        print(json.dumps({'ok': True, 'value': main(sys.argv[1:])}))
    except (OSError, ValueError, subprocess.SubprocessError):
        print(json.dumps({'ok': False, 'message': '녹화 파일 또는 기본 재생기를 확인하세요.'}))
        sys.exit(1)
