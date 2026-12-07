"""Linux regular-file copy with anonymous staging and no-replace publication."""
import os
import stat
from threading import Event, Lock

CHUNK = 1024 * 1024


def copy_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def directory_identity(info):
    return (info.st_dev, info.st_ino)


class CopyCancelled(Exception):
    pass


class CopyControl:
    def __init__(self):
        self.cancelled = Event()
        self._lock = Lock()
        self._done = 0

    def check(self):
        if self.cancelled.is_set():
            raise CopyCancelled()

    def update(self, done):
        with self._lock:
            self._done = done

    @property
    def done(self):
        with self._lock:
            return self._done


def copy_file(source, expected, destination, expected_directory, control):
    """Copy bytes only (0600); never unlink or modify a source/existing target.

    O_TMPFILE support and /proc/self/fd are required. Once published, success
    is irrevocable even if cancellation or directory sync occurs afterwards.
    """
    name = os.path.basename(source)
    if not name or name in ('.', '..') or not os.path.isabs(source) or not os.path.isabs(destination):
        raise ValueError('invalid path')
    control.check()
    directory = os.open(destination, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if directory_identity(os.fstat(directory)) != expected_directory:
            raise ValueError('destination changed')
        try:
            os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(name)
        pinned = os.open(source, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(pinned)
            if not stat.S_ISREG(info.st_mode) or copy_identity(info) != expected:
                raise ValueError('source changed')
            fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            try:
                if copy_identity(os.fstat(fd)) != expected:
                    raise ValueError('source changed')
                tmp = os.open('.', os.O_TMPFILE | os.O_WRONLY | os.O_CLOEXEC, 0o600, dir_fd=directory)
                try:
                    done = 0
                    while done < info.st_size:
                        control.check()
                        data = os.read(fd, min(CHUNK, info.st_size - done))
                        if not data:
                            raise ValueError('source shortened')
                        view = memoryview(data)
                        while view:
                            control.check()
                            count = os.write(tmp, view)
                            if count <= 0:
                                raise OSError('short write')
                            view = view[count:]
                            done += count
                            control.update(done)
                    if copy_identity(os.fstat(fd)) != expected:
                        raise ValueError('source changed')
                    os.fsync(tmp)
                    if (copy_identity(os.fstat(fd)) != expected
                            or copy_identity(os.lstat(source)) != expected
                            or directory_identity(os.lstat(destination)) != expected_directory):
                        raise ValueError('source or destination changed')
                    control.check()
                    # Atomic linkat with no replacement, including symlinks.
                    os.link(f'/proc/self/fd/{tmp}', name, dst_dir_fd=directory, follow_symlinks=True)
                    try:
                        os.fsync(directory)
                    except OSError:
                        return 'published-unsynced'
                    return 'published'
                finally:
                    os.close(tmp)
            finally:
                os.close(fd)
        finally:
            os.close(pinned)
    finally:
        os.close(directory)
