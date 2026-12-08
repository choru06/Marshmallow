"""Shared local file boundaries for note backups and documents."""
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import stat
import uuid

from .notes_store import NotesError


def _check_destination_directory(path, directory):
    # A pinned directory can survive a rename. Do not report that the
    # selected pathname was saved if it now refers to a different directory.
    if not os.path.samestat(os.fstat(directory), path.parent.stat()):
        raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path.parent)


@contextmanager
def publish_new_file(path, *, before_publish=None):
    """Write a private temporary file and publish without replacing a name."""
    path = Path(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        temporary = ".mallow-notes-" + uuid.uuid4().hex
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        try:
            try:
                # Keep the written inode pinned until the published name is
                # verified, even after the buffered writer has closed.
                with os.fdopen(fd, "wb", closefd=False) as target:
                    yield target
                    target.flush()
                    written = _read_stamp(os.fstat(fd))
                    os.fsync(target.fileno())
                if before_publish is not None:
                    before_publish()
                _check_destination_directory(path, directory)
                if _read_stamp(os.fstat(fd)) != written:
                    raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                os.link(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory,
                        follow_symlinks=False)
            finally:
                os.unlink(temporary, dir_fd=directory)
            # File fsync alone does not persist the new directory entry. Sync
            # after publishing and removing the temporary name, on the same fd.
            try:
                # Linking and unlinking legitimately change ctime. Check
                # content metadata across publication, then compare the full
                # stamp during the directory sync, including ctime.
                linked = _read_stamp(os.fstat(fd))
                if linked[:4] != written[:4]:
                    raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                os.fsync(directory)
                _check_destination_directory(path, directory)
                published = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                if _read_stamp(published) != linked:
                    raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
            except OSError as exc:
                # Publication already happened. Never remove the completed file
                # or claim a durable export when the filesystem cannot confirm it.
                raise NotesError("export-sync-failed") from exc
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def _read_stamp(info):
    # Ignore atime: reading the file may update it. ctime also detects
    # same-size edits that preserve the original modification time.
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_regular_file(path, max_bytes, invalid_code, limit_code):
    # Pin the selected inode without opening a device or FIFO for reading.
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if stat.S_ISLNK(info.st_mode):
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), path)
        if not stat.S_ISREG(info.st_mode):
            raise NotesError(invalid_code)
        if info.st_size > max_bytes:
            raise NotesError(limit_code)
        # Reopen only the verified inode, never look up the original path again.
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            opened = os.fstat(source.fileno())
            if opened.st_size > max_bytes:
                raise NotesError(limit_code)
            if not stat.S_ISREG(opened.st_mode) or _read_stamp(info) != _read_stamp(opened):
                raise NotesError("import-file-changed")
            # Use the verified size as a read hint, not a new limit. A large
            # fixed read allocates the full backup allowance even for tiny files.
            raw = source.read(opened.st_size + 1)
            if len(raw) > opened.st_size and len(raw) <= max_bytes:
                # Preserve bounded reads when actual data exceeds the reported size.
                raw += source.read(max_bytes + 1 - len(raw))
            after = os.fstat(source.fileno())
        if len(raw) > max_bytes or after.st_size > max_bytes:
            raise NotesError(limit_code)
        if _read_stamp(info) != _read_stamp(after):
            raise NotesError("import-file-changed")
        # A renamed ancestor can leave the opened inode unchanged. Confirm
        # the selected path still names it before returning bytes for import.
        # Keep the inode pinned during this observation; never reopen by name.
        try:
            named = os.lstat(path)
        except OSError as exc:
            raise NotesError("import-file-changed") from exc
        if not stat.S_ISREG(named.st_mode) or not os.path.samestat(info, named):
            raise NotesError("import-file-changed")
        return raw
    finally:
        os.close(pinned)
