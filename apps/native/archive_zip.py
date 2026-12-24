"""Bounded ZIP creation/extraction with no-replace publication (Linux)."""
import os
import errno
import shutil
import stat
import struct
import tempfile
import time
import datetime
import unicodedata
import zipfile
import zlib
from contextlib import contextmanager

from .archive_fs import (CHUNK, check_cancel, _plan, FLAGS, MAX_ENTRIES, MAX_DEPTH,
                         _rename_noreplace, directory_identity, entry_identity)
from .notes_files import publish_new_file
from .notes_store import NotesError

MAX_BYTES = 2 * 1024**3
MAX_ARCHIVE = 3 * 1024**3
MAX_CENTRAL = 8 * 1024**2
# Reserve beyond the extracted bytes for directories and filesystem metadata.
SPACE_RESERVE = 1024**2


class ArchiveSpaceError(OSError):
    """The destination filesystem cannot hold the extracted output."""

    def __init__(self, needed, available):
        super().__init__(errno.ENOSPC, 'not enough space for extraction')
        self.needed = needed
        self.available = available


class StagingLeftError(OSError):
    """An unpublished staging folder could not be removed and was left in place."""

    def __init__(self, leftover):
        super().__init__('ZIP staging cleanup failed')
        self.leftover = leftover


def check_free_space(target, sizes, directories=0, *, statvfs=None):
    """Refuse before writing when the target filesystem cannot hold the output."""
    info = (statvfs or os.statvfs)(target)
    block = max(1, info.f_frsize or info.f_bsize or 4096)
    needed = SPACE_RESERVE + block * (directories + 1)
    for size in sizes:
        needed += -(-size // block) * block
    available = info.f_bavail * block
    if needed > available:
        raise ArchiveSpaceError(needed, available)
    return needed, available


def _zip_date(mtime_ns):
    """DOS timestamps are local wall time with two-second resolution."""
    seconds = mtime_ns // 1_000_000_000
    try:
        date = time.localtime(seconds)[:6]
    except (OverflowError, OSError, ValueError):
        date = (1979, 1, 1, 0, 0, 0) if seconds < 0 else (2108, 1, 1, 0, 0, 0)
    return min(max(date, (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 23, 59, 58))


def _zip_mtime(info):
    # Extended Timestamp (Info-ZIP 0x5455) stores signed Unix seconds.
    # Only the modification field is needed; central records may omit atime/ctime.
    extra = info.extra
    offset = 0
    while offset + 4 <= len(extra):
        kind, length = struct.unpack_from('<HH', extra, offset)
        offset += 4
        if offset + length > len(extra):
            break
        if kind == 0x5455 and length >= 5 and extra[offset] & 1:
            return struct.unpack_from('<i', extra, offset + 1)[0] * 1_000_000_000
        offset += length
    try:
        datetime.datetime(*info.date_time)
        return int(time.mktime((*info.date_time, 0, 0, -1))) * 1_000_000_000
    except (ValueError, OverflowError, OSError):
        # A malformed optional timestamp must not prevent content recovery.
        return None


def _restore_mtime(fd, mtime):
    if mtime is not None:
        os.utime(fd, ns=(os.fstat(fd).st_atime_ns, mtime))


def _component(name):
    if (not name or name in ('.', '..') or name != name.strip()
            or any(c in '/\\:' or unicodedata.category(c) in ('Cc', 'Cf') for c in name)
            or len(name.encode('utf-8')) > 255):
        raise ValueError('unsupported ZIP path component')
    return name


def _parts(name, directory, components=None):
    """Split and validate; components caches nested names' portable keys."""
    if directory and name.endswith('/'):
        name = name[:-1]
    raw_parts = name.split('/')
    if components is None or len(raw_parts) == 1:
        parts = tuple(_component(part) for part in raw_parts)
    else:
        parts = tuple(raw_parts)
        for part in parts:
            if part not in components:
                components[part] = unicodedata.normalize('NFC', _component(part)).casefold()
    if len(parts) > MAX_DEPTH + 2 or len(name.encode('utf-8')) > 4096:
        raise ValueError('ZIP path limit')
    return parts


@contextmanager
def _source(path, expected, directory=False):
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(fd)
        if entry_identity(before) != expected or not (stat.S_ISDIR(before.st_mode) if directory else stat.S_ISREG(before.st_mode)):
            raise ValueError('source changed or unsupported')
        yield fd
        if entry_identity(os.fstat(fd)) != expected or entry_identity(os.lstat(path)) != expected:
            raise ValueError('source changed')
    finally:
        os.close(fd)


def _open_staged_directory(path, *, dir_fd=None):
    # Do not adopt a different directory substituted between observation
    # and open. Creation itself cannot provide an atomic inode receipt.
    observed = os.stat(path, dir_fd=dir_fd, follow_symlinks=False)
    if not stat.S_ISDIR(observed.st_mode):
        raise ValueError('staging directory changed')
    expected = directory_identity(observed)
    fd = os.open(path, FLAGS, dir_fd=dir_fd)
    try:
        if directory_identity(os.fstat(fd)) != expected:
            raise ValueError('staging directory changed')
        return fd, expected
    except BaseException:
        os.close(fd)
        raise


def _check_stage_root(stage, name, staged_root):
    if directory_identity(os.stat(name, dir_fd=stage, follow_symlinks=False)) != directory_identity(os.fstat(staged_root)):
        raise ValueError('staging output changed')


def _remove_staged_output(stage, name, staged_root):
    # Never pass either replaceable root name to recursive deletion. The
    # pinned output directory is the only tree owned by this extraction.
    _check_stage_root(stage, name, staged_root)
    listing = os.open('.', FLAGS, dir_fd=staged_root)
    try:
        with os.scandir(listing) as entries:
            for entry in entries:
                _check_stage_root(stage, name, staged_root)
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.name, dir_fd=staged_root)
                else:
                    os.unlink(entry.name, dir_fd=staged_root)
    finally:
        os.close(listing)
    _check_stage_root(stage, name, staged_root)
    os.rmdir(name, dir_fd=stage)


def _publish(destination, destination_id, name, cancel, build, *, before_publish):
    _component(name)
    if not os.path.isabs(destination):
        raise ValueError('absolute destination required')
    check_cancel(cancel)
    dest = os.open(destination, FLAGS)
    staged_root = None
    try:
        if directory_identity(os.fstat(dest)) != destination_id:
            raise ValueError('destination changed')
        try:
            os.stat(name, dir_fd=dest, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError(name)
        stage_path = tempfile.mkdtemp(prefix='.mallow-zip-', dir=f'/proc/self/fd/{dest}')
        stage = None
        stage_id = None
        published = False
        durable = True
        try:
            stage, stage_id = _open_staged_directory(stage_path)
            os.mkdir(name, 0o700, dir_fd=stage)
            staged_root, _ = _open_staged_directory(name, dir_fd=stage)
            # Keep writes anchored to the output we created, not a name
            # that can be replaced while the archive is being extracted.
            build(f'/proc/self/fd/{staged_root}/.')
            # The ZIP path limit counts member paths, not the new output root.
            # Use the same limits as extraction when observing the staged tree.
            _check_stage_root(stage, name, staged_root)
            before = entry_identity(os.fstat(staged_root))
            manifest = _plan(staged_root, before, destination_id, cancel,
                             max_entries=MAX_ENTRIES + 1, max_depth=MAX_DEPTH + 2)
            check_cancel(cancel)
            before_publish()
            if (directory_identity(os.lstat(destination)) != destination_id
                    or directory_identity(os.lstat(stage_path)) != stage_id
                    or entry_identity(os.stat(name, dir_fd=stage, follow_symlinks=False)) != before):
                raise ValueError('destination or staging changed')
            _rename_noreplace(stage, name, dest, cancel)
            published = True
            try:
                receipt = entry_identity(os.fstat(staged_root))
            except OSError:
                receipt = None
            try:
                os.fsync(stage)
            except OSError:
                durable = False
        finally:
            try:
                if stage_id is None or directory_identity(os.lstat(stage_path)) != stage_id:
                    raise ValueError('staging changed')
                if not published and staged_root is not None:
                    _remove_staged_output(stage, name, staged_root)
                # Never recursively delete the stage name, even on failure.
                # A foreign entry or a replaced stage remains for inspection.
                if directory_identity(os.lstat(stage_path)) != stage_id:
                    raise ValueError('staging changed')
                os.rmdir(stage_path)
            except (OSError, ValueError):
                if not published:
                    # Report the hidden folder that remains; never delete it here.
                    raise StagingLeftError(os.path.join(destination, os.path.basename(stage_path)))
                durable = False
            finally:
                if stage is not None:
                    os.close(stage)
        # Persist publication and staging removal before the final observation.
        try:
            os.fsync(dest)
        except OSError:
            durable = False
        try:
            if (receipt is None or receipt[:-1] != before[:-1]
                    or entry_identity(os.fstat(staged_root)) != receipt):
                raise ValueError('published ZIP root changed')
            expected = ((manifest[0][0], True, receipt),) + manifest[1:]
            # Publication is irreversible; a late cancellation is not a rollback.
            if (_plan(staged_root, receipt, destination_id, None,
                      max_entries=MAX_ENTRIES + 1, max_depth=MAX_DEPTH + 2) != expected
                    or entry_identity(os.stat(name, dir_fd=dest, follow_symlinks=False)) != receipt
                    or directory_identity(os.lstat(destination)) != destination_id):
                raise ValueError('published ZIP tree changed')
        except (OSError, ValueError):
            return False
        return durable
    finally:
        if staged_root is not None:
            os.close(staged_root)
        os.close(dest)


def _transfer(src, dst, size, cancel, report):
    done = 0
    while done < size:
        check_cancel(cancel)
        data = src.read(min(CHUNK, size - done))
        if not data:
            raise ValueError('unexpected end of data')
        if dst.write(data) != len(data):
            raise OSError('short write')
        done += len(data)
        report(done)
    if src.read(1):
        raise ValueError('unexpected extra data')
    check_cancel(cancel)


def _check_create_names(root_name, plan):
    names = set()
    components = {}
    for relative, is_dir, _ in plan:
        parts = _parts(root_name + ('/' + relative if relative else ''), is_dir, components)
        if len(parts) == 1:
            key = (unicodedata.normalize('NFC', parts[0]).casefold(),)
            components[parts[0]] = key[0]
        else:
            key = tuple(components[part] for part in parts)
        if key in names:
            raise ValueError('conflicting ZIP paths')
        names.add(key)


def create_zip(source, expected, destination, destination_id, name, cancel, progress=None, *, compression=zipfile.ZIP_DEFLATED):
    """Create a conventional ZIP from one scanned file or directory."""
    if compression not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError('unsupported compression')
    if not os.path.isabs(source) or not name.lower().endswith('.zip'):
        raise ValueError('absolute source and ZIP name required')
    root_name = _component(os.path.basename(source))
    folder = stat.S_ISDIR(expected[2])
    if folder and os.path.commonpath([os.path.realpath(source), os.path.realpath(destination)]) == os.path.realpath(source):
        raise ValueError('destination inside source')

    def build(out):
        with _source(source, expected, folder) as pinned:
            if folder:
                root = os.open('.', FLAGS, dir_fd=pinned)
                try:
                    plan = _plan(root, expected, destination_id, cancel)
                finally:
                    os.close(root)
            else:
                plan = (('', False, expected),)
            total = sum(identity[3] for _, is_dir, identity in plan if not is_dir)
            if total > MAX_BYTES:
                raise ValueError('ZIP byte limit')
            _check_create_names(root_name, plan)
            if progress:
                progress(0, total)
            done = 0
            with zipfile.ZipFile(out, 'w', compression=compression, allowZip64=False) as archive:
                for relative, is_dir, identity in plan:
                    check_cancel(cancel)
                    arcname = root_name + ('/' + relative if relative else '')
                    info = zipfile.ZipInfo(arcname + ('/' if is_dir else ''), _zip_date(identity[4]))
                    seconds = identity[4] // 1_000_000_000
                    if -(2**31) <= seconds < 2**31:
                        info.extra = struct.pack('<HHBi', 0x5455, 5, 1, seconds)
                    info.create_system = 3
                    info.external_attr = ((stat.S_IFDIR | 0o700) if is_dir else (stat.S_IFREG | 0o600)) << 16
                    if is_dir:
                        archive.writestr(info, b'')
                        continue
                    info.compress_type = compression
                    info.file_size = identity[3]
                    path = f'/proc/self/fd/{pinned}/{relative}' if folder else source
                    with _source(path, identity) as item:
                        with open(f'/proc/self/fd/{item}', 'rb') as src, archive.open(info, 'w') as dst:
                            _transfer(src, dst, identity[3], cancel,
                                      lambda n: progress(done + n, total) if progress else None)
                    done += identity[3]
            out.flush()
            size = os.fstat(out.fileno()).st_size
            if size > MAX_ARCHIVE:
                raise ValueError('ZIP output limit')
            _central(out, size, cancel=cancel)
            return plan

    plan = None

    def before_publish():
        check_cancel(cancel)
        with _source(source, expected, folder) as pinned:
            if folder:
                root = os.open('.', FLAGS, dir_fd=pinned)
                try:
                    if _plan(root, expected, destination_id, cancel) != plan:
                        raise ValueError('source tree changed')
                finally:
                    os.close(root)
        check_cancel(cancel)

    _component(name)
    if not os.path.isabs(destination):
        raise ValueError('absolute destination required')
    check_cancel(cancel)
    try:
        with publish_new_file(os.path.join(destination, name), nofollow_parent=True,
                              expected_directory=destination_id, readable=True,
                              prefix='.mallow-zip-', before_publish=before_publish,
                              before_link=lambda: check_cancel(cancel)) as out:
            plan = build(out)
            check_cancel(cancel)
    except NotesError as error:
        if error.code == 'export-sync-failed':
            return False
        raise
    except OSError as error:
        if error.errno == errno.ESTALE:
            raise ValueError('destination or staging changed') from error
        raise
    except zipfile.LargeZipFile as error:
        raise ValueError('ZIP64 unsupported') from error
    return True


def _central(stream, size, *, cancel=None):
    if cancel is not None:
        check_cancel(cancel)
    # Check the conventional end record before ZipFile allocates its directory.
    stream.seek(max(0, size - 65557))
    tail = stream.read(65557)
    offset = tail.rfind(b'PK\x05\x06')
    if offset < 0 or len(tail) - offset < 22:
        raise ValueError('invalid ZIP end record')
    _, disk, cd_disk, local_count, count, length, start, comment = struct.unpack_from('<4s4H2LH', tail, offset)
    end = size - len(tail) + offset
    if (disk or cd_disk or local_count != count or count > MAX_ENTRIES or length > MAX_CENTRAL
            or start + length != end or offset + 22 + comment != len(tail)):
        raise ValueError('unsupported ZIP directory')
    if end >= 20:
        stream.seek(end - 20)
        if stream.read(4) == b'PK\x06\x07':
            raise ValueError('ZIP64 unsupported')
    # Reject forged counts before ZipFile allocates one object per entry.
    # The directory length is already capped. Scan one bounded byte buffer,
    # avoiding a read/seek/tell cycle per member. Do not retain it in ZipFile.
    if cancel is not None:
        check_cancel(cancel)
    stream.seek(start)
    directory = stream.read(length)
    if len(directory) != length:
        raise ValueError('invalid ZIP central header')
    position = 0
    for _ in range(count):
        if cancel is not None:
            check_cancel(cancel)
        if position + 46 > length or not directory.startswith(b'PK\x01\x02', position):
            raise ValueError('invalid ZIP central header')
        sizes = struct.unpack_from('<3H', directory, position + 28)
        position += 46 + sum(sizes)
        if position > length:
            raise ValueError('ZIP central directory overrun')
    if position != length:
        raise ValueError('ZIP entry count mismatch')
    if cancel is not None:
        check_cancel(cancel)
    return count


def _extract_plan(archive, count, *, cancel=None):
    if cancel is not None:
        check_cancel(cancel)
    infos = archive.infolist()
    if len(infos) != count:
        raise ValueError('ZIP entry count mismatch')
    paths, explicit, entries = {}, set(), []
    components = {}
    total = 0
    for info in infos:
        if cancel is not None:
            check_cancel(cancel)
        directory = info.is_dir()
        if info.orig_filename != info.filename:
            raise ValueError('truncated ZIP name')
        parts = _parts(info.filename, directory, components)
        mode = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
        # Same checks and order as before; the suffix only names the reason.
        if mode not in (0, stat.S_IFDIR if directory else stat.S_IFREG):
            raise ValueError('unsupported ZIP entry: link or special file')
        if info.flag_bits & 1:
            raise ValueError('unsupported ZIP entry: encrypted')
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError('unsupported ZIP entry: compression method')
        if directory and info.file_size != 0:
            raise ValueError('unsupported ZIP entry: nonempty directory')
        # Stored entries are not compressed or encrypted. ZipExtFile can
        # otherwise truncate extra stored bytes to file_size and accept the
        # CRC of just that prefix (including a supposedly empty entry).
        if info.compress_type == zipfile.ZIP_STORED and info.compress_size != info.file_size:
            raise ValueError('ZIP stored size mismatch')
        if parts in explicit:
            raise ValueError('duplicate ZIP entry')
        explicit.add(parts)
        # Normalize each distinct component once, then reuse its prefix keys.
        normalized = (tuple(components[part] for part in parts) if len(parts) > 1
                      else (unicodedata.normalize('NFC', parts[0]).casefold(),))
        # An exact known directory implies that every ancestor was already
        # checked and remains a directory. Check the leaf only; on a miss
        # retain root-to-leaf validation and the original error order.
        start = 1
        if len(parts) > 2 and paths.get(normalized[:-1]) == (parts[:-1], True):
            start = len(parts)
        for i in range(start, len(parts) + 1):
            p = parts[:i]
            key = normalized[:i]
            is_dir = i < len(parts) or directory
            if key in paths and paths[key] != (p, is_dir):
                raise ValueError('conflicting ZIP paths')
            paths[key] = (p, is_dir)
            if len(paths) > MAX_ENTRIES:
                raise ValueError('ZIP entry limit')
        total += info.file_size
        if total > MAX_BYTES:
            raise ValueError('ZIP byte limit')
        entries.append((parts, info))
    if cancel is not None:
        check_cancel(cancel)
    return entries, sorted(p for p, directory in paths.values() if directory), total


def _member_chunks(archive, stream, info, cancel, *, chunk_size=CHUNK):
    """Yield bounded member data and verify the complete compression stream."""
    # ZipFile.open trusts the central compression method and encryption bit.
    # Check the actual local header for both supported methods before reading
    # any payload; the central directory alone cannot validate that header.
    check_cancel(cancel)
    stream.seek(info.header_offset)
    header = stream.read(30)
    if len(header) != 30 or header[:4] != b'PK\x03\x04':
        raise zipfile.BadZipFile('invalid ZIP local header')
    flags, method = struct.unpack_from('<HH', header, 6)
    if method != info.compress_type or flags & (0x01 | 0x20 | 0x40):
        raise ValueError('invalid ZIP local header')
    name_length, extra_length = struct.unpack_from('<HH', header, 26)
    data_offset = info.header_offset + 30 + name_length + extra_length
    # Keep ZipFile's local-header, filename, encryption and overlap checks.
    with archive.open(info) as member:
        if info.compress_type == zipfile.ZIP_STORED:
            size = 0
            while True:
                check_cancel(cancel)
                data = member.read(chunk_size)
                if not data:
                    break
                size += len(data)
                if size > info.file_size:
                    raise ValueError('ZIP size mismatch')
                yield data
            if size != info.file_size:
                raise ValueError('ZIP size mismatch')
            check_cancel(cancel)
            return
    # ZipExtFile stops at the declared output length, potentially before
    # Deflate's end marker. Read the already-validated compressed span
    # directly, using public ZipInfo offsets and the local header lengths.
    stream.seek(data_offset)
    decoder = zlib.decompressobj(-zlib.MAX_WBITS)
    remaining, size, crc = info.compress_size, 0, 0
    pending = b''
    while not decoder.eof:
        check_cancel(cancel)
        if not pending and remaining:
            count = min(chunk_size, remaining)
            pending = stream.read(count)
            if len(pending) != count:
                raise ValueError('truncated ZIP compressed data')
            remaining -= count
        # A single extra byte is enough to reject a forged smaller size.
        try:
            data = decoder.decompress(pending, min(chunk_size, info.file_size - size + 1))
        except zlib.error as error:
            raise ValueError('invalid ZIP deflate stream') from error
        tail = decoder.unconsumed_tail
        if not data and len(tail) == len(pending) and not decoder.eof:
            raise ValueError('truncated ZIP deflate stream')
        pending = tail
        size += len(data)
        if size > info.file_size:
            raise ValueError('ZIP size mismatch')
        if data:
            crc = zlib.crc32(data, crc)
            yield data
    if remaining or pending or decoder.unused_data:
        raise ValueError('extra ZIP compressed data')
    if size != info.file_size:
        raise ValueError('ZIP size mismatch')
    if crc != info.CRC:
        raise zipfile.BadZipFile('Bad CRC-32 for ZIP member')
    check_cancel(cancel)


def extract_zip(source, expected, destination, destination_id, name, cancel, progress=None):
    """Extract into one new folder, never merge into an existing directory."""
    if not os.path.isabs(source):
        raise ValueError('absolute source required')
    if expected[3] > MAX_ARCHIVE:
        raise ValueError('ZIP input limit')

    def build(target):
        with _source(source, expected) as pinned, open(f'/proc/self/fd/{pinned}', 'rb') as stream:
            count = _central(stream, expected[3], cancel=cancel)
            with zipfile.ZipFile(stream) as archive:
                entries, directories, total = _extract_plan(archive, count, cancel=cancel)
                check_cancel(cancel)
                # Before the first write: a full disk must not leave a partial tree.
                check_free_space(target, (info.file_size for _, info in entries if not info.is_dir()),
                                 len(directories))
                for parts in directories:
                    check_cancel(cancel)
                    os.mkdir(os.path.join(target, *parts), 0o700)
                if progress:
                    progress(0, total)
                done = 0
                directory_times = {}
                for parts, info in entries:
                    check_cancel(cancel)
                    if info.is_dir():
                        # Directory entries are zero-length but still have a
                        # local header and CRC that must match their catalog.
                        for chunk in _member_chunks(archive, stream, info, cancel):
                            if chunk:
                                raise ValueError('nonempty ZIP directory')
                        directory_times[parts] = _zip_mtime(info)
                        continue
                    with open(os.path.join(target, *parts), 'xb') as dst:
                        os.fchmod(dst.fileno(), 0o600)
                        for chunk in _member_chunks(archive, stream, info, cancel):
                            if dst.write(chunk) != len(chunk):
                                raise OSError('short write')
                            done += len(chunk)
                            if progress:
                                progress(done, total)
                        dst.flush()
                        _restore_mtime(dst.fileno(), _zip_mtime(info))
                        os.fsync(dst.fileno())
                for parts in reversed([()] + directories):
                    check_cancel(cancel)
                    fd = os.open(os.path.join(target, *parts), FLAGS)
                    try:
                        # Children are complete before restoring parent times.
                        _restore_mtime(fd, directory_times.get(parts))
                        os.fsync(fd)
                    finally:
                        os.close(fd)

    def before_publish():
        # The staged tree walk can outlast the original input observation.
        # Reopen only the approved regular inode before publishing output.
        with _source(source, expected):
            pass

    try:
        return _publish(destination, destination_id, name, cancel, build,
                        before_publish=before_publish)
    except (zipfile.BadZipFile, EOFError, zlib.error, NotImplementedError) as error:
        raise ValueError('invalid ZIP data') from error
