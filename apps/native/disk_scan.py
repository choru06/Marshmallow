"""Read-only bounded Linux allocated-byte scanner, without Qt."""
import heapq
import os
from pathlib import Path
import stat
import sys
import time

MAX_ENTRIES = 100_000
MAX_DEPTH = 48
MAX_ROWS = 100
MAX_SECONDS = 15
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
TYPE_SUFFIXES = {
    'images': '.png .jpg .jpeg .webp .tif .tiff .exr .hdr .tga .bmp .gif .svg .psd .kra',
    'models': '.blend .fbx .obj .stl .glb .gltf .usd .usda .usdc .abc .dae .ma .mb .max .ztl .spp',
    'video': '.mp4 .mkv .mov .avi .webm .m4v .mpeg .mpg',
    'audio': '.wav .flac .mp3 .ogg .opus .m4a .aac',
    'archives': '.zip .7z .rar .tar .gz .xz .bz2 .zst',
    'documents': '.pdf .txt .md .doc .docx .odt .ppt .pptx .xls .xlsx .csv .epub',
    'code': '.py .js .ts .qml .rs .c .cpp .h .json .yaml .yml .toml .html .css .sh',
}
SUFFIX_TYPE = {suffix: category for category, suffixes in TYPE_SUFFIXES.items() for suffix in suffixes.split()}


def file_category(name):
    # scandir supplies a single filename, not a path. Keep pathlib's
    # version-specific leading-dot semantics for names consisting of dots
    # before the suffix. A trailing dot cannot match any known extension.
    dot = name.rfind('.')
    if dot <= 0 or dot == len(name) - 1:
        return 'other'
    if name.startswith('.') and not name[:dot].strip('.'):
        suffix = Path(name).suffix
    else:
        suffix = name[dot:]
    return SUFFIX_TYPE.get(suffix.lower(), 'other')


def open_directory(path):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts or len(os.fsencode(path)) > 4096:
        raise ValueError('invalid-directory')
    fd = os.open('/', DIR_FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def boot_clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def directory_stamp(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def scan(path, cancelled=lambda: False, clock=boot_clock, progress=None):
    path = Path(path)
    start = clock()
    fd = open_directory(path)
    try:
        root = os.fstat(fd)
    except BaseException:
        os.close(fd)
        raise
    visited, dirs = set(), set()
    files, children = [], []
    logical_files, logical_children = [], []
    by_type = {}
    counters = dict(entries=0, errors=0, links=0, mounts=0, duplicates=0, special=0, depth=0, changed=0)
    reason = ''
    dirs.add((root.st_dev, root.st_ino))
    sequence = 0
    additive_encoding = (sys.getfilesystemencoding() in ('utf-8', 'ascii')
                         and sys.getfilesystemencodeerrors() == 'surrogateescape')

    def stop():
        nonlocal reason
        if reason:
            return True
        if cancelled():
            reason = 'cancelled'
        elif counters['entries'] >= MAX_ENTRIES:
            reason = 'entry-limit'
        elif clock() - start >= MAX_SECONDS:
            reason = 'time-limit'
        return bool(reason)

    def keep_pair(physical, logical_heap, target, name, a, l, is_dir):
        nonlocal sequence
        sequence += 1
        physical_full = len(physical) >= MAX_ROWS
        logical_full = len(logical_heap) >= MAX_ROWS
        # Equal scores still retain the newest observation in each heap.
        physical_wanted = not physical_full or a >= physical[0][0]
        logical_wanted = not logical_full or l >= logical_heap[0][0]
        if not physical_wanted and not logical_wanted:
            return
        row = dict(path=target, name=name, allocated=a, logical=l, directory=is_dir)
        if physical_wanted:
            (heapq.heapreplace if physical_full else heapq.heappush)(physical, (a, sequence, row))
        if logical_wanted:
            (heapq.heapreplace if logical_full else heapq.heappush)(logical_heap, (l, sequence, row))

    def walk(folder, absolute, depth, before):
        allocated = logical = 0
        if depth > MAX_DEPTH:
            counters['depth'] += 1
            return allocated, logical
        # The path is display-only; directory traversal remains fd-relative.
        prefix = absolute if absolute.endswith('/') else absolute + '/'
        # UTF-8/ASCII with surrogateescape is additive across this slash.
        # Other filesystem encodings retain the original complete check.
        prefix_bytes = (len(os.fsencode(prefix))
                        if additive_encoding and len(prefix) >= 128 and not prefix.isascii() else None)
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if stop():
                        break
                    counters['entries'] += 1
                    if progress is not None and counters['entries'] % 256 == 0:
                        progress(counters['entries'])
                    try:
                        info = entry.stat(follow_symlinks=False)
                        name = entry.name
                        target = prefix + name
                        if prefix_bytes is None:
                            path_bytes = len(os.fsencode(target))
                        else:
                            path_bytes = prefix_bytes + (len(name) if name.isascii() else len(os.fsencode(name)))
                        if path_bytes > 4096:
                            counters['errors'] += 1
                            continue
                        if stat.S_ISLNK(info.st_mode):
                            counters['links'] += 1
                            continue
                        if info.st_dev != root.st_dev:
                            counters['mounts'] += 1
                            continue
                        ident = info.st_dev, info.st_ino
                        is_dir = stat.S_ISDIR(info.st_mode)
                        if is_dir:
                            if ident in dirs:
                                counters['duplicates'] += 1
                                continue
                            child = os.open(name, DIR_FLAGS, dir_fd=folder)
                            try:
                                actual = os.fstat(child)
                                if (actual.st_dev, actual.st_ino) != ident:
                                    raise OSError('directory changed')
                                dirs.add(ident)
                                # Retain the first observation, not the later open
                                # stamp: changes between stat and open also make
                                # this recursive aggregate a partial observation.
                                a, l = walk(child, target, depth+1, info)
                                a += actual.st_blocks * 512
                            finally:
                                os.close(child)
                        elif stat.S_ISREG(info.st_mode):
                            if info.st_nlink > 1:
                                if ident in visited:
                                    counters['duplicates'] += 1
                                    continue
                                visited.add(ident)
                            a, l = info.st_blocks * 512, info.st_size
                            category = file_category(name)
                            aggregate = by_type.get(category)
                            if aggregate is None:
                                aggregate = by_type[category] = dict(name=category, allocated=0, logical=0, count=0)
                            aggregate['allocated'] += a
                            aggregate['logical'] += l
                            aggregate['count'] += 1
                            keep_pair(files, logical_files, target, name, a, l, False)
                        else:
                            counters['special'] += 1
                            continue
                        allocated += a
                        logical += l
                        if depth == 0:
                            keep_pair(children, logical_children, target, name, a, l, is_dir)
                    except OSError:
                        counters['errors'] += 1
        except OSError:
            counters['errors'] += 1
        try:
            if depth != 0 and directory_stamp(os.fstat(folder)) != directory_stamp(before):
                counters['changed'] += 1
        except OSError:
            counters['errors'] += 1
        return allocated, logical

    try:
        allocated, logical = (0, 0) if stop() else walk(fd, str(path), 0, root)
        # The pinned descriptor can outlive the selected pathname. Reopen
        # without following links and reject a replaced root before reporting.
        reopened = open_directory(path)
        try:
            current = os.fstat(reopened)
            if (current.st_dev, current.st_ino) != (root.st_dev, root.st_ino):
                raise ValueError('root-directory-changed')
            if directory_stamp(current) != directory_stamp(root):
                counters['changed'] += 1
        finally:
            os.close(reopened)
        # A cancellation/deadline can arrive during the final entry. Do not
        # label that observation complete merely because iteration ended.
        if not reason:
            if cancelled():
                reason = 'cancelled'
            elif clock() - start >= MAX_SECONDS:
                reason = 'time-limit'
    finally:
        os.close(fd)
    rows = [r for _, _, r in sorted(children, reverse=True)]
    logical_rows = [r for _, _, r in sorted(logical_children, reverse=True)]
    return dict(path=str(path), allocated=allocated, logical=logical, children=rows,
                other=max(0, allocated-sum(r['allocated'] for r in rows)),
                files=[r for _, _, r in sorted(files, reverse=True)],
                logicalChildren=logical_rows,
                logicalFiles=[r for _, _, r in sorted(logical_files, reverse=True)],
                logicalOther=max(0, logical-sum(r['logical'] for r in logical_rows)), counters=counters,
                categories=sorted(by_type.values(), key=lambda r: r['name']),
                reason=reason, complete=not reason and not counters['errors'] and not counters['depth'] and not counters['changed'])
