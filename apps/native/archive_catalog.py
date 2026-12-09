"""Read-only ZIP directory inspection and explicit operation identities."""
import os
import stat
import zipfile
from .archive_fs import directory_identity, entry_identity, check_cancel
from .archive_zip import MAX_ARCHIVE, _source, _central, _extract_plan, _component


def capture(path, directory=None):
    if not isinstance(path, str) or not os.path.isabs(path) or '..' in path.split('/') or len(os.fsencode(path)) > 4096:
        raise ValueError('invalid path')
    info = os.lstat(path)
    folder = stat.S_ISDIR(info.st_mode)
    if not (folder or stat.S_ISREG(info.st_mode)) or (directory is not None and folder != directory):
        raise ValueError('unsupported source')
    return directory_identity(info) if directory is True else entry_identity(info)


def inspect_zip(path, expected, cancel):
    if expected[3] > MAX_ARCHIVE:
        raise ValueError('ZIP input limit')
    check_cancel(cancel)
    with _source(path, expected) as pinned, open(f'/proc/self/fd/{pinned}', 'rb') as stream:
        count = _central(stream, expected[3], cancel=cancel)
        with zipfile.ZipFile(stream) as archive:
            entries, directories, total = _extract_plan(archive, count, cancel=cancel)
            check_cancel(cancel)
            rows = [dict(name='/'.join(parts), directory=info.is_dir(), size=info.file_size,
                         packed=info.compress_size, method='Stored' if info.compress_type == zipfile.ZIP_STORED else 'Deflate')
                    for parts, info in entries]
    check_cancel(cancel)
    return dict(rows=rows, total=total, count=count, directories=len(directories), packed=sum(r['packed'] for r in rows))


def verify_zip(path, expected, cancel, progress=None):
    """Read and CRC-check every member without writing extracted data."""
    if expected[3] > MAX_ARCHIVE:
        raise ValueError('ZIP input limit')
    check_cancel(cancel)
    with _source(path, expected) as pinned, open(f'/proc/self/fd/{pinned}', 'rb') as stream:
        count = _central(stream, expected[3], cancel=cancel)
        with zipfile.ZipFile(stream) as archive:
            entries, _, total = _extract_plan(archive, count, cancel=cancel)
            done = 0
            if progress:
                progress(0, total)
            for _, info in entries:
                check_cancel(cancel)
                size = 0
                with archive.open(info) as member:
                    while True:
                        check_cancel(cancel)
                        chunk = member.read(256 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > info.file_size:
                            raise ValueError('ZIP size mismatch')
                        if progress:
                            progress(done + size, total)
                if size != info.file_size:
                    raise ValueError('ZIP size mismatch')
                done += size
            check_cancel(cancel)
    check_cancel(cancel)
    return count


def output_name(value, create):
    if type(value) is not str:
        raise ValueError('invalid name')
    name = _component(value)
    if create and not name.lower().endswith('.zip'):
        raise ValueError('ZIP extension required')
    return name
