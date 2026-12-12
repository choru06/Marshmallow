"""Bounded recursive copy, publishing the complete directory without replacement."""
import os
import stat
import uuid
from contextlib import ExitStack

from .files_copy import copy_file, check_cancel
from .files_move import _rename_noreplace
from .files_mutations import directory_identity, entry_identity, verify_published_entry

MAX_ENTRIES = 5000
MAX_DEPTH = 32
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _plan(root, expected, destination_id, cancel):
    rows, seen = [], set()

    def visit(fd, relative, identity, depth):
        if cancel is not None:
            check_cancel(cancel)
        if depth > MAX_DEPTH or len(rows) >= MAX_ENTRIES:
            raise ValueError('folder copy limit exceeded')
        info = os.fstat(fd)
        key = directory_identity(info)
        if (entry_identity(info) != identity or info.st_dev != expected[0]
                or key in seen or key == destination_id):
            raise ValueError('changed directory, mount, cycle or nested destination')
        seen.add(key)
        rows.append((relative, True, identity))
        with os.scandir(fd) as entries:
            for item in entries:
                if cancel is not None:
                    check_cancel(cancel)
                if len(rows) >= MAX_ENTRIES:
                    raise ValueError('folder copy limit exceeded')
                item.name.encode('utf-8')
                child = item.stat(follow_symlinks=False)
                path = os.path.join(relative, item.name)
                child_id = entry_identity(child)
                if stat.S_ISDIR(child.st_mode):
                    child_fd = os.open(item.name, FLAGS, dir_fd=fd)
                    try:
                        visit(child_fd, path, child_id, depth + 1)
                    finally:
                        os.close(child_fd)
                elif stat.S_ISREG(child.st_mode) and child.st_dev == expected[0]:
                    rows.append((path, False, child_id))
                else:
                    raise ValueError('links, special files and nested mounts unsupported')
        if entry_identity(os.fstat(fd)) != identity:
            raise ValueError('directory changed during scan')

    visit(root, '', expected, 0)
    return tuple(sorted(rows))


def _cleanup(created):
    """Remove only the entries created by this operation, not arbitrary trees."""
    clean = True
    for path, is_directory, expected in reversed(created):
        try:
            info = os.lstat(path)
            actual = directory_identity(info) if is_directory else entry_identity(info)
            if actual != expected:
                raise ValueError('staging entry changed')
            if is_directory:
                os.rmdir(path)
            else:
                os.unlink(path)
        except (OSError, ValueError):
            clean = False
    return clean


def copy_folder(source, expected, destination, destination_id, cancel, progress=None):
    """Return True on publication and sync, False on post-publication warning.

    The source is never removed. Before publication a failure leaves no final
    directory; cleanup failure is reported and private staging may remain.
    """
    if not os.path.isabs(source) or not os.path.isabs(destination):
        raise ValueError('absolute paths required')
    name = os.path.basename(source)
    if not name or name in ('.', '..'):
        raise ValueError('invalid source name')
    if os.path.commonpath([os.path.realpath(source), os.path.realpath(destination)]) == os.path.realpath(source):
        raise ValueError('destination inside source')
    check_cancel(cancel)
    with ExitStack() as stack:
        def opened(path, **kwargs):
            fd = os.open(path, FLAGS, **kwargs)
            stack.callback(os.close, fd)
            return fd

        root = opened(source)
        dest = opened(destination)
        if directory_identity(os.fstat(dest)) != destination_id:
            raise ValueError('destination changed')
        try:
            os.stat(name, dir_fd=dest, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(name)
        plan = _plan(root, expected, destination_id, cancel)
        total = sum(identity[3] for _, directory, identity in plan if not directory)
        if progress is not None:
            progress(0, total)
        check_cancel(cancel)
        stage_name = '.mallow-folder-' + uuid.uuid4().hex
        os.mkdir(stage_name, 0o700, dir_fd=dest)
        stage = None
        stage_id = None
        created = []
        directories = {}
        directory_mtimes = {}
        directory_receipts = {}
        published = False
        durable = True
        clean = True
        try:
            # Observe the newly created name before opening it. A replacement
            # between this observation and open is not owned by this job.
            info = os.stat(stage_name, dir_fd=dest, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError('staging directory changed')
            observed_stage_id = directory_identity(info)
            stage = opened(stage_name, dir_fd=dest)
            if directory_identity(os.fstat(stage)) != observed_stage_id:
                raise ValueError('staging directory changed')
            # Only a verified descriptor establishes ownership for cleanup.
            stage_id = observed_stage_id
            prefix = f'/proc/self/fd/{stage}/{name}'
            source_prefix = f'/proc/self/fd/{root}'
            done = 0
            for relative, is_directory, identity in plan:
                check_cancel(cancel)
                target = os.path.join(prefix, relative) if relative else prefix
                parent = os.path.dirname(target)
                parent_id = directories[parent] if relative else stage_id
                if relative and directory_identity(os.lstat(parent)) != parent_id:
                    raise ValueError('staging parent changed')
                if is_directory:
                    os.mkdir(target, 0o700)
                    identity_created = directory_identity(os.lstat(target))
                    directories[target] = identity_created
                    directory_mtimes[target] = identity[4]
                    created.append((target, True, identity_created))
                else:
                    src = os.path.join(source_prefix, relative)
                    expected_file = identity[:2] + identity[3:]
                    def report(count):
                        if progress is not None:
                            progress(done + count, total)
                    copied = copy_file(src, expected_file, parent, parent_id, cancel, report,
                                       record_published=lambda stamp: created.append((target, False, stamp)),
                                       _defer_directory_sync=True)
                    if not copied:
                        raise OSError('file staging cleanup or sync failed')
                    done += identity[3]
            # File data was synced individually; batch only private directory
            # entries, children before parents, before the exclusive rename.
            for path, is_directory, identity in reversed(created):
                if is_directory:
                    check_cancel(cancel)
                    fd = os.open(path, FLAGS)
                    try:
                        info = os.fstat(fd)
                        if directory_identity(info) != identity:
                            raise ValueError('staging directory changed')
                        # Restore mtime only after all children have been
                        # created. Record the actual filesystem precision.
                        os.utime(fd, ns=(info.st_atime_ns, directory_mtimes[path]))
                        directory_receipts[path] = entry_identity(os.fstat(fd))
                        os.fsync(fd)
                    finally:
                        os.close(fd)
            # Check the source first so the last tree walk checks the staged
            # output, rather than leaving it unchecked during the source walk.
            if (_plan(root, expected, destination_id, cancel) != plan
                    or entry_identity(os.lstat(source)) != expected
                    or directory_identity(os.lstat(destination)) != destination_id
                    or directory_identity(os.stat(stage_name, dir_fd=dest, follow_symlinks=False)) != stage_id):
                raise ValueError('source or destination changed')
            # Refuse to publish if any unexpected or replaced staged entry is
            # present. Cleanup still removes only our recorded entries.
            # Pin the verified root through publication and final sync.
            staged_root = opened(name, dir_fd=stage)
            staged = _plan(staged_root, entry_identity(os.fstat(staged_root)), destination_id, cancel)
            recorded = {path: (is_directory, directory_receipts[path] if is_directory else identity)
                        for path, is_directory, identity in created}
            actual = {}
            for relative, is_directory, identity in staged:
                path = os.path.join(prefix, relative) if relative else prefix
                actual[path] = (is_directory, identity)
            if actual != recorded:
                raise ValueError('staging contents changed')
            # Cancellation may yield to another actor. Recheck selected
            # path identities after this final cooperative boundary.
            check_cancel(cancel)
            if (entry_identity(os.lstat(source)) != expected
                    or directory_identity(os.lstat(destination)) != destination_id
                    or directory_identity(os.stat(stage_name, dir_fd=dest, follow_symlinks=False)) != stage_id
                    or entry_identity(os.stat(name, dir_fd=stage, follow_symlinks=False)) != staged[0][2]):
                raise ValueError('source or destination changed')
            _rename_noreplace(stage, name, dest)
            published = True
            try:
                receipt = entry_identity(os.fstat(staged_root))
            except OSError:
                receipt = None
            # The rename removed an entry from the staging directory.
            try:
                os.fsync(stage)
            except OSError:
                durable = False
        finally:
            if not published:
                clean = _cleanup(created)
            try:
                if stage_id is None or directory_identity(os.stat(stage_name, dir_fd=dest, follow_symlinks=False)) != stage_id:
                    raise ValueError('staging directory changed')
                os.rmdir(stage_name, dir_fd=dest)
            except (OSError, ValueError):
                clean = False
            if not clean and not published:
                raise OSError('folder staging cleanup failed')
        # Sync the destination after removing the staging directory, even
        # when cleanup or staging sync failed. Publication is not rolled back.
        try:
            os.fsync(dest)
        except OSError:
            durable = False
        if (receipt is None or receipt[:-1] != staged[0][2][:-1]
                or entry_identity(os.fstat(staged_root)) != receipt):
            raise ValueError('published folder changed')
        # A descendant content edit does not change the root directory stamp.
        # Check the entire bounded manifest again after the final sync, not
        # just its root. Publication has committed: a late cancellation must
        # not report an already published folder as cancelled.
        expected_published = ((staged[0][0], True, receipt),) + staged[1:]
        if _plan(staged_root, receipt, destination_id, None) != expected_published:
            raise ValueError('published folder contents changed')
        verify_published_entry(dest, destination, destination_id, name, receipt)
        return durable and clean
