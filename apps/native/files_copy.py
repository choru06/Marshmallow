"""Cancellable regular-file copy with exclusive publication on Linux."""
import errno
import os
import stat
import uuid
from contextlib import ExitStack

from .files_preview import file_identity
from .files_mutations import directory_identity, entry_identity, verify_published_entry

CHUNK = 1024 * 1024
KERNEL_COPY_MIN = 8 * CHUNK


class CopyCancelled(RuntimeError):
    pass


def check_cancel(cancel):
    if cancel.is_set():
        raise CopyCancelled('copy cancelled')


def _copy_range(src, out, done, end, cancel, progress):
    # One reusable buffer for a multi-chunk userspace transfer. Keep the
    # single-chunk read path (including small copies and short final extents).
    buffer = None
    if end - done > CHUNK:
        check_cancel(cancel)
        buffer = memoryview(bytearray(CHUNK))
    while done < end:
        check_cancel(cancel)
        size = min(CHUNK, end - done)
        if buffer is None:
            view = memoryview(os.read(src, size))
        else:
            count = os.readv(src, (buffer[:size],))
            view = buffer[:count]
        if not view:
            raise ValueError('source shortened')
        while view:
            check_cancel(cancel)
            written = os.write(out, view)
            if written <= 0:
                raise OSError('short write')
            view = view[written:]
            done += written
            if progress is not None:
                progress(done)
    return done


def _copy_kernel(src, out, size, cancel, progress, *, start=0):
    """Try bounded in-kernel transfers; return the completed logical offset."""
    done = start
    while done < size:
        check_cancel(cancel)
        try:
            count = os.copy_file_range(src, out, min(CHUNK, size - done))
        except OSError as error:
            if error.errno not in (errno.EXDEV, errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS):
                raise
            break
        if not count:
            # Some filesystems return zero instead of an unsupported error.
            # The streaming path will detect a genuinely shortened source.
            break
        done += count
        if progress is not None:
            progress(done)
    if done < size:
        os.lseek(src, done, os.SEEK_SET)
        os.lseek(out, done, os.SEEK_SET)
    return done


def _data_range(src, offset, size):
    try:
        start = os.lseek(src, offset, os.SEEK_DATA)
    except OSError as error:
        if error.errno != errno.ENXIO:
            raise
        # No more allocated data, including an entirely sparse file.
        return size, size
    end = os.lseek(src, start, os.SEEK_HOLE)
    if not offset <= start < end <= size:
        raise ValueError('source extent changed')
    return start, end


def _copy_payload(src, out, before, cancel, progress):
    size = before.st_size
    done = 0
    # Only query extents when fewer allocated bytes than logical size are
    # reported. Preserve the sparse path independently of kernel copy.
    if (before.st_blocks * 512 < size and hasattr(os, 'SEEK_DATA')
            and hasattr(os, 'SEEK_HOLE')):
        # Defer the same-filesystem check until a large data extent exists.
        # One unsupported kernel transfer disables this path for the rest
        # of the file, not just the current extent.
        kernel_available = None
        while done < size:
            check_cancel(cancel)
            try:
                start, end = _data_range(src, done, size)
            except OSError as error:
                if error.errno not in (errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS):
                    raise
                # An unsupported query may have moved the source offset.
                # Resume the ordinary copy at the last committed logical byte.
                os.lseek(src, done, os.SEEK_SET)
                os.lseek(out, done, os.SEEK_SET)
                break
            os.lseek(src, start, os.SEEK_SET)
            if start > done:
                os.lseek(out, start, os.SEEK_SET)
                done = start
                if progress is not None:
                    progress(done)
            if end - done >= KERNEL_COPY_MIN and kernel_available is not False:
                if kernel_available is None:
                    kernel_available = (hasattr(os, 'copy_file_range')
                                        and os.fstat(out).st_dev == before.st_dev)
                if kernel_available:
                    done = _copy_kernel(src, out, end, cancel, progress, start=done)
                    if done < end:
                        kernel_available = False
            done = _copy_range(src, out, done, end, cancel, progress)
        else:
            check_cancel(cancel)
            # Seeking alone does not extend a trailing hole or all-hole file.
            os.ftruncate(out, size)
            return
    elif (size >= KERNEL_COPY_MIN and before.st_blocks * 512 >= size
            and hasattr(os, 'copy_file_range') and os.fstat(out).st_dev == before.st_dev):
        # Restrict the fast path to regular files on the same filesystem.
        done = _copy_kernel(src, out, size, cancel, progress)
    _copy_range(src, out, done, size, cancel, progress)

def copy_file(source, expected, destination, destination_id, cancel, progress=None, *,
              record_published=None, _defer_directory_sync=False, source_directory=None):
    """Copy bytes and modification time; report cleanup and sync success.

    source_directory optionally binds the source parent to its snapshot identity.
    Cross-pane callers should pass it alongside the existing destination identity.
    """
    if _defer_directory_sync and record_published is None:
        raise ValueError('deferred sync requires a folder publication receipt')
    if not os.path.isabs(source) or not os.path.isabs(destination):
        raise ValueError('absolute paths required')
    name = os.path.basename(source)
    if not name or name in ('.', '..'):
        raise ValueError('invalid source name')
    check_cancel(cancel)
    with ExitStack() as stack:
        def opened(path, flags, **kwargs):
            fd = os.open(path, flags | os.O_CLOEXEC, **kwargs)
            stack.callback(os.close, fd)
            return fd

        parent = os.path.dirname(source)
        if source_directory is not None:
            source_fd = opened(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            if directory_identity(os.fstat(source_fd)) != source_directory:
                raise ValueError('source directory changed')
            pinned = opened(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=source_fd)
        else:
            pinned = opened(source, os.O_PATH | os.O_NOFOLLOW)
        before = os.fstat(pinned)
        if not stat.S_ISREG(before.st_mode) or file_identity(before) != expected:
            raise ValueError('source changed')
        src = opened(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK)
        if file_identity(os.fstat(src)) != expected:
            raise ValueError('source changed')
        dst = opened(destination, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        if directory_identity(os.fstat(dst)) != destination_id:
            raise ValueError('destination changed')
        # A cheap early collision check; link below is the atomic check.
        try:
            os.stat(name, dir_fd=dst, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(name)
        check_cancel(cancel)
        stage_name = '.mallow-copy-' + uuid.uuid4().hex
        os.mkdir(stage_name, mode=0o700, dir_fd=dst)
        stage = None
        stage_id = None
        out = None
        out_id = None
        published = False
        cleaned = True
        try:
            # Observe the reserved name before opening it. Do not adopt a
            # directory substituted between that observation and open.
            observed = os.stat(stage_name, dir_fd=dst, follow_symlinks=False)
            if not stat.S_ISDIR(observed.st_mode):
                raise ValueError('staging directory changed')
            candidate_id = directory_identity(observed)
            stage = opened(stage_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=dst)
            if directory_identity(os.fstat(stage)) != candidate_id:
                raise ValueError('staging directory changed')
            stage_id = candidate_id
            out = opened('data', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         mode=0o600, dir_fd=stage)
            out_id = directory_identity(os.fstat(out))
            _copy_payload(src, out, before, cancel, progress)
            if os.read(src, 1) or file_identity(os.fstat(src)) != expected:
                raise ValueError('source changed')
            # Set the source mtime on the private pinned output before the
            # durability barrier. Keep the output's own access time and mode.
            os.utime(out, ns=(os.fstat(out).st_atime_ns, before.st_mtime_ns))
            written_info = os.fstat(out)
            written = file_identity(written_info)
            os.fsync(out)
            check_cancel(cancel)
            # The cancellation checkpoint may yield to another actor.
            # Recheck selected paths before publication, as the move engine does.
            if (file_identity(os.fstat(src)) != expected
                    or file_identity(os.lstat(source)) != expected
                    or directory_identity(os.lstat(destination)) != destination_id
                    or (source_directory is not None
                        and directory_identity(os.lstat(parent)) != source_directory)):
                raise ValueError('source or destination changed')
            # Publication must refer to the synced inode, not a replacement
            # at the staging name. Keep both descriptors pinned for cleanup.
            if (directory_identity(os.stat(stage_name, dir_fd=dst, follow_symlinks=False)) != stage_id
                    or file_identity(os.fstat(out)) != written
                    or file_identity(os.stat('data', dir_fd=stage, follow_symlinks=False)) != written):
                raise ValueError('staging entry changed')
            # Publish the complete inode only if the destination name is free.
            # Link the pinned output, never resolve the staging name again.
            # A name swap between validation and link must not publish a
            # foreign inode. Linux linkat follows this procfd magic link.
            check_cancel(cancel)
            os.link(f'/proc/self/fd/{out}', name, dst_dir_fd=dst, follow_symlinks=True)
            published = True
        finally:
            try:
                if out is not None:
                    # Linking changes ctime; compare the pinned inode and type
                    # rather than the pre-publication content stamp.
                    if directory_identity(os.stat('data', dir_fd=stage, follow_symlinks=False)) != out_id:
                        raise ValueError('staging file replaced')
                    os.unlink('data', dir_fd=stage)
            except (OSError, ValueError):
                cleaned = False
            try:
                if stage is None or directory_identity(os.stat(stage_name, dir_fd=dst, follow_symlinks=False)) != stage_id:
                    raise ValueError('staging directory replaced')
                os.rmdir(stage_name, dir_fd=dst)
            except (OSError, ValueError):
                cleaned = False
            # Do not report a committed copy as failed just because staging
            # cleanup failed; the caller can show an explicit warning.
            if not cleaned and not published:
                raise OSError('copy staging cleanup failed')
        # The file data is synced before publication, but the new directory
        # entry and staging removal need their own durability barrier.
        # Once published, report a warning rather than undoing the copy.
        receipt = None
        try:
            receipt = entry_identity(os.fstat(out))
            if receipt[:-1] != entry_identity(written_info)[:-1]:
                receipt = None
            elif record_published is not None:
                record_published(receipt)
        except (OSError, ValueError):
            cleaned = False
        # Only the private folder staging path defers this barrier. Its
        # owner syncs every created directory before publishing the tree.
        if not _defer_directory_sync:
            try:
                os.fsync(dst)
            except OSError:
                cleaned = False
        # Even when durability is uncertain, do not count an observed
        # replacement as a completed copy or delete the replacement.
        if receipt is None or entry_identity(os.fstat(out)) != receipt:
            raise ValueError('published file changed')
        verify_published_entry(dst, destination, destination_id, name, receipt)
        return cleaned
