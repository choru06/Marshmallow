"""Bounded ZIP extraction into a new directory, without replacing existing data."""
import os
import stat
import struct
import unicodedata
import uuid
import zipfile
from contextlib import contextmanager

from .files_copy import CHUNK, CopyCancelled as Cancelled, check_cancel
from .files_move import _rename_noreplace as _publish
from .files_mutations import directory_identity as directory_id, entry_identity as identity

MAX_ENTRIES = 5000
MAX_DEPTH = 32
MAX_INPUT = 2 * 1024**3
MAX_OUTPUT = 2 * 1024**3
MAX_CENTRAL = 8 * 1024**2
MAX_RATIO = 1000
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _component(name):
    if (not isinstance(name, str) or not name or name in ('.', '..')
            or name != name.strip() or len(name.encode('utf-8')) > 255
            or any(c in '/\\:' or unicodedata.category(c) in ('Cc', 'Cf') for c in name)):
        raise ValueError('invalid ZIP path component')
    return name


def _central(stream, size):
    # Bound both bytes and number of records before ZipFile allocates objects.
    stream.seek(max(0, size - 65557))
    tail = stream.read(65557)
    offset = tail.rfind(b'PK\x05\x06')
    if offset < 0 or len(tail) - offset < 22:
        raise ValueError('invalid ZIP end record')
    _, disk, cd_disk, local, count, length, start, comment = struct.unpack_from('<4s4H2LH', tail, offset)
    end = size - len(tail) + offset
    if (disk or cd_disk or local != count or count > MAX_ENTRIES or length > MAX_CENTRAL
            or start + length != end or offset + 22 + comment != len(tail)):
        raise ValueError('unsupported ZIP directory')
    if end >= 20:
        stream.seek(end - 20)
        if stream.read(4) == b'PK\x06\x07':
            raise ValueError('ZIP64 unsupported')
    stream.seek(start)
    for _ in range(count):
        header = stream.read(46)
        if len(header) != 46 or header[:4] != b'PK\x01\x02':
            raise ValueError('invalid ZIP central header')
        compressed, expanded = struct.unpack_from('<2I', header, 20)
        names, extra, comments, disk = struct.unpack_from('<4H', header, 28)
        local_offset, = struct.unpack_from('<I', header, 42)
        if (disk or 0xffffffff in (compressed, expanded, local_offset)
                or local_offset >= start or stream.tell() + names + extra + comments > end):
            raise ValueError('unsupported ZIP central header')
        stream.seek(names + extra + comments, os.SEEK_CUR)
    if stream.tell() != end:
        raise ValueError('ZIP entry count mismatch')
    return count


def _plan(archive, count, cancel):
    infos = archive.infolist()
    if len(infos) != count:
        raise ValueError('ZIP count mismatch')
    paths, explicit, files = {}, set(), []
    total = 0
    for info in infos:
        check_cancel(cancel)
        folder = info.is_dir()
        name = info.filename[:-1] if folder else info.filename
        if info.orig_filename != info.filename or len(name.encode('utf-8')) > 4096:
            raise ValueError('invalid ZIP name')
        parts = tuple(_component(part) for part in name.split('/'))
        if len(parts) > MAX_DEPTH:
            raise ValueError('ZIP depth limit')
        mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
        if (mode not in (0, stat.S_IFDIR if folder else stat.S_IFREG) or info.flag_bits & 1
                or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or (folder and info.file_size != 0)):
            raise ValueError('unsupported ZIP member')
        if parts in explicit:
            raise ValueError('duplicate ZIP member')
        explicit.add(parts)
        for i in range(1, len(parts) + 1):
            path = parts[:i]
            key = tuple(unicodedata.normalize('NFC', part).casefold() for part in path)
            is_dir = i < len(parts) or folder
            if key in paths and paths[key] != (path, is_dir):
                raise ValueError('conflicting ZIP paths')
            paths[key] = (path, is_dir)
            if len(paths) > MAX_ENTRIES:
                raise ValueError('ZIP entry limit')
        total += info.file_size
        if total > MAX_OUTPUT or info.file_size > max(1, info.compress_size) * MAX_RATIO:
            raise ValueError('ZIP expansion limit')
        if not folder:
            files.append((parts, info))
    return sorted(path for path, folder in paths.values() if folder), files, total


@contextmanager
def _directory(root, parts, records):
    fd = os.dup(root)
    try:
        for i, part in enumerate(parts, 1):
            child = os.open(part, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            if directory_id(os.fstat(fd)) != records[parts[:i]]:
                raise ValueError('staging directory changed')
        yield fd
    finally:
        os.close(fd)


def _cleanup(stage, records, folders):
    clean = True
    for parts in reversed(records):
        try:
            with _directory(stage, parts[:-1], records) as parent:
                actual = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                if directory_id(actual) != records[parts]:
                    raise ValueError('staging entry changed')
                if parts in folders:
                    os.rmdir(parts[-1], dir_fd=parent)
                else:
                    os.unlink(parts[-1], dir_fd=parent)
        except (OSError, ValueError):
            clean = False
    return clean


def _extract(archive, dest, destination, expected_dest, name, directories, files, total,
             stream, source, expected, cancel, progress):
    stage_name = '.mallow-unzip-' + uuid.uuid4().hex
    os.mkdir(stage_name, 0o700, dir_fd=dest)
    stage = None
    records, folders, verified = {}, set(), {}
    children = {(): {name}}
    published = False
    clean = True
    try:
        stage = os.open(stage_name, FLAGS, dir_fd=dest)
        stage_id = directory_id(os.fstat(stage))
        for parts in [(name,)] + [(name,) + p for p in directories]:
            check_cancel(cancel)
            with _directory(stage, parts[:-1], records) as parent:
                os.mkdir(parts[-1], 0o700, dir_fd=parent)
                records[parts] = directory_id(os.stat(parts[-1], dir_fd=parent, follow_symlinks=False))
                folders.add(parts)
                children.setdefault(parts[:-1], set()).add(parts[-1])
                children[parts] = set()
        done = 0
        if progress is not None:
            progress(0, total)
        for relative, info in files:
            check_cancel(cancel)
            parts = (name,) + relative
            with _directory(stage, parts[:-1], records) as parent, archive.open(info) as src:
                fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=parent)
                try:
                    records[parts] = directory_id(os.fstat(fd))
                    children[parts[:-1]].add(parts[-1])
                    left = info.file_size
                    while left:
                        check_cancel(cancel)
                        chunk = src.read(min(CHUNK, left))
                        if not chunk:
                            raise ValueError('short ZIP data')
                        view = memoryview(chunk)
                        while view:
                            check_cancel(cancel)
                            count = os.write(fd, view)
                            if count <= 0:
                                raise OSError('short write')
                            left -= count
                            done += count
                            view = view[count:]
                            if progress is not None:
                                progress(done, total)
                    if src.read(1):
                        raise ValueError('extra ZIP data')
                    os.fsync(fd)
                    verified[parts] = identity(os.fstat(fd))
                finally:
                    os.close(fd)
        # Verify the complete staging tree and sync directories before publication.
        for parts, expected_names in reversed(tuple(children.items())):
            check_cancel(cancel)
            with _directory(stage, parts, records) as folder:
                with os.scandir(folder) as entries:
                    actual_names = set()
                    for entry in entries:
                        actual_names.add(entry.name)
                        child = parts + (entry.name,)
                        if child not in records:
                            raise ValueError('unexpected staged entry')
                        info = entry.stat(follow_symlinks=False)
                        if directory_id(info) != records[child] or (child in verified and identity(info) != verified[child]):
                            raise ValueError('staging entry changed')
                    if actual_names != expected_names:
                        raise ValueError('staging entries missing')
                os.fsync(folder)
        if (identity(os.fstat(stream.fileno())) != expected or identity(os.lstat(source)) != expected
                or directory_id(os.lstat(destination)) != expected_dest
                or directory_id(os.stat(stage_name, dir_fd=dest, follow_symlinks=False)) != stage_id):
            raise ValueError('source or destination changed')
        check_cancel(cancel)
        _publish(stage, name, dest)
        published = True
        try:
            os.fsync(dest)
        except OSError:
            clean = False
    finally:
        if stage is not None:
            if not published:
                clean = _cleanup(stage, records, folders)
            try:
                if directory_id(os.stat(stage_name, dir_fd=dest, follow_symlinks=False)) != stage_id:
                    raise ValueError('staging changed')
                os.rmdir(stage_name, dir_fd=dest)
            except (OSError, ValueError):
                clean = False
            finally:
                os.close(stage)
        else:
            clean = False
        if not clean and not published:
            raise OSError('ZIP staging cleanup failed')
    return clean


def extract_zip(source, expected, destination, destination_id, name, cancel, progress=None):
    """Extract one ZIP into a new folder. True means publication and sync confirmed."""
    _component(name)
    if not os.path.isabs(source) or not os.path.isabs(destination):
        raise ValueError('absolute paths required')
    check_cancel(cancel)
    pinned = os.open(source, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(pinned)
        if not stat.S_ISREG(before.st_mode) or identity(before) != expected or before.st_size > MAX_INPUT:
            raise ValueError('source changed, unsupported or too large')
        with open(f'/proc/self/fd/{pinned}', 'rb') as stream:
            if identity(os.fstat(stream.fileno())) != expected:
                raise ValueError('source changed')
            count = _central(stream, before.st_size)
            with zipfile.ZipFile(stream) as archive:
                directories, files, total = _plan(archive, count, cancel)
                dest = os.open(destination, FLAGS)
                try:
                    if directory_id(os.fstat(dest)) != destination_id:
                        raise ValueError('destination changed')
                    try:
                        os.stat(name, dir_fd=dest, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        raise FileExistsError(name)
                    return _extract(archive, dest, destination, destination_id, name, directories, files,
                                    total, stream, source, expected, cancel, progress)
                finally:
                    os.close(dest)
    finally:
        os.close(pinned)
