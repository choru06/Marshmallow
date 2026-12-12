"""Shared local file boundaries for note backups and documents."""
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import stat
import uuid

from .notes_store import NotesError


def _check_destination_directory(path, directory, nofollow_parent=False):
    # A pinned directory can survive a rename. Do not report that the
    # selected pathname was saved if it now refers to a different directory.
    if not os.path.samestat(os.fstat(directory), path.parent.stat(follow_symlinks=not nofollow_parent)):
        raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path.parent)


@contextmanager
def publish_new_file(path, *, nofollow_parent=False, expected_directory=None, readable=False,
                     prefix=".mallow-notes-", before_publish=None, before_link=None):
    """Write privately and publish without replacement.

    before_publish may revalidate the source; before_link is a cheap final
    cancellation check after the destination/staging observations.
    """
    path = Path(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
    if nofollow_parent:
        flags |= os.O_NOFOLLOW
    directory = os.open(path.parent, flags)
    try:
        info = os.fstat(directory)
        if expected_directory is not None and (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)) != expected_directory:
            raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path.parent)
        _check_destination_directory(path, directory, nofollow_parent)
        # Avoid writing a large export when the name already exists. The
        # final fd-based link remains exclusive if a name appears later.
        try:
            os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), path)
        if prefix not in (".mallow-notes-", ".mallow-zip-", ".mallow-opml-"):
            raise ValueError("invalid staging prefix")
        temporary = prefix + uuid.uuid4().hex
        mode = os.O_RDWR if readable else os.O_WRONLY
        fd = os.open(temporary, mode | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        published = False
        cleanup_error = None
        try:
            try:
                # A restrictive umask must not produce an unreadable backup.
                os.fchmod(fd, 0o600)
                # Keep the written inode pinned until the published name is
                # verified, even after the buffered writer has closed.
                with os.fdopen(fd, "w+b" if readable else "wb", closefd=False) as target:
                    yield target
                    target.flush()
                    info = os.fstat(fd)
                    if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                            or info.st_uid != os.geteuid() or info.st_nlink != 1):
                        raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                    written = _publication_stamp(info)
                    os.fsync(target.fileno())
                # The caller may revalidate its source/cancellation after a
                # potentially slow fsync, before the irreversible link.
                if before_publish is not None:
                    before_publish()
                _check_destination_directory(path, directory, nofollow_parent)
                if (_publication_stamp(os.fstat(fd)) != written
                        or _publication_stamp(os.stat(temporary, dir_fd=directory, follow_symlinks=False)) != written):
                    raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                # Linux linkat with AT_SYMLINK_FOLLOW publishes the pinned
                # inode, not a potentially replaced staging pathname.
                if before_link is not None:
                    before_link()
                os.link(f'/proc/self/fd/{fd}', path.name, dst_dir_fd=directory,
                        follow_symlinks=True)
                published = True
            finally:
                try:
                    # Link/unlink changes ctime. Compare identity, not the
                    # pre-publication content stamp, before removing our name.
                    named = os.stat(temporary, dir_fd=directory, follow_symlinks=False)
                    if not os.path.samestat(os.fstat(fd), named):
                        raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                    os.unlink(temporary, dir_fd=directory)
                except OSError as exc:
                    if not published:
                        raise
                    cleanup_error = exc
            # File fsync alone does not persist the new directory entry. Sync
            # after publishing and removing the temporary name, on the same fd.
            try:
                # Linking and unlinking legitimately change ctime. Check
                # content, ownership, mode and the restored single link count
                # across publication. Only ctime may legitimately differ.
                linked = _publication_stamp(os.fstat(fd))
                os.fsync(directory)
                if linked[:-1] != written[:-1]:
                    raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                _check_destination_directory(path, directory, nofollow_parent)
                published_info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                if (_publication_stamp(published_info) != linked
                        or _publication_stamp(os.fstat(fd)) != linked):
                    raise OSError(errno.ESTALE, os.strerror(errno.ESTALE), path)
                if cleanup_error is not None:
                    raise cleanup_error
            except OSError as exc:
                # Publication already happened. Never remove the completed file
                # or claim a durable export when the filesystem cannot confirm it.
                raise NotesError("export-sync-failed") from exc
        finally:
            os.close(fd)
    finally:
        os.close(directory)


def _publication_stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_mode, info.st_uid, info.st_gid, info.st_nlink, info.st_ctime_ns)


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
        try:
            with os.fdopen(fd, "rb", closefd=False) as source:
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
        finally:
            os.close(fd)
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
        if named.st_size > max_bytes:
            raise NotesError(limit_code)
        if _read_stamp(info) != _read_stamp(named) or info.st_mode != named.st_mode:
            raise NotesError("import-file-changed")
        return raw
    finally:
        os.close(pinned)
