# SPDX-License-Identifier: MIT
"""Bounded ELF dependency candidate graph, never invoke the ELF or loader."""
from collections import Counter, deque
import os
from pathlib import Path
import platform
import stat
import time

from .binary_details import elf_details
from .core import CompatError, checked_file
from .elf_launch import NATIVE
from .identity import file_stamp, optional_fingerprint

MAX_OBJECTS = 48
MAX_EDGES = 128
MAX_PROBES = 1024
MAX_DIRS = 24
MAX_EXTRAS = 8
MAX_SECONDS = 4.0
TRIPLETS = {(62, 64, 'little'): ('x86_64-linux-gnu',), (3, 32, 'little'): ('i386-linux-gnu',),
            (183, 64, 'little'): ('aarch64-linux-gnu',), (40, 32, 'little'): ('arm-linux-gnueabihf', 'arm-linux-gnueabi'),
            (20, 32, 'big'): ('powerpc-linux-gnu',), (21, 64, 'big'): ('powerpc64-linux-gnu',),
            (21, 64, 'little'): ('powerpc64le-linux-gnu',), (22, 64, 'big'): ('s390x-linux-gnu',),
            (4, 32, 'big'): ('m68k-linux-gnu',), (43, 64, 'big'): ('sparc64-linux-gnu',),
            (243, 64, 'little'): ('riscv64-linux-gnu',), (258, 64, 'little'): ('loongarch64-linux-gnu',)}


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def read_object(path):
    """Pin the regular inode before opening its bytes; never open a device/FIFO."""
    actual = Path(path).resolve(strict=True)
    pinned = os.open(actual, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = (str(actual), *file_stamp(os.fstat(pinned)))
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            if (str(actual), *file_stamp(os.fstat(stream.fileno()))) != before:
                raise ValueError('changed file')
            head = stream.read(64)
            if (len(head) < 52 or head[:4] != b'\x7fELF' or head[4] not in (1, 2)
                    or head[5] not in (1, 2) or head[6] != 1 or head[7] not in (0, 3)
                    or head[8:11] in (b'AI\x01', b'AI\x02')):
                raise ValueError('unsupported ELF')
            endian = 'little' if head[5] == 1 else 'big'
            kind, machine = (int.from_bytes(head[i:i+2], endian) for i in (16, 18))
            if kind not in (2, 3) or not machine or int.from_bytes(head[20:24], endian) != 1:
                raise ValueError('unsupported ELF type')
            details = elf_details(stream, before[5], search_paths=True)
            if details['status'] != 'parsed' or not details.get('load_segments'):
                raise ValueError('unsupported program headers')
            if ((str(actual), *file_stamp(os.fstat(stream.fileno()))) != before
                    or optional_fingerprint(path) != before):
                raise ValueError('changed file')
        return dict(details, path=str(actual), identity=before, elf_type=kind,
                    abi=(machine, 64 if head[4] == 2 else 32, endian))
    finally:
        os.close(pinned)


def canonical_stamp(actual):
    # The lookup name has just been resolved. Check the regular canonical
    # entry without following a replacement symlink at its final component.
    # Every original alias is still re-resolved at report publication.
    return str(actual), *file_stamp(os.lstat(actual))


def absolute(value):
    if (not isinstance(value, str) or not 0 < len(value) <= 4096 or not value.startswith('/')
            or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or '..' in value.split('/') or '$' in value):
        raise CompatError('절대 라이브러리 디렉터리 경로를 확인해 주세요.')
    return Path(value)


def root_path(value):
    if value is None:
        return None, None
    try:
        root = absolute(value).resolve(strict=True)
        info = root.stat()
        fp = optional_fingerprint(root, directory=True)
        if (root == Path('/') or not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid())
                or info.st_mode & 0o022 or not os.access(root, os.R_OK | os.X_OK)
                or fp != (str(root), info.st_dev, info.st_ino, info.st_uid, info.st_mode)):
            raise ValueError('invalid guest root')
        return root, fp
    except (OSError, ValueError, RuntimeError) as exc:
        raise CompatError('게스트 sysroot를 확인해 주세요.') from exc


def inside(path, root):
    return root is None or path.is_relative_to(root)


def lookup_dirs(obj, root, extras):
    defaults = ['/lib', '/usr/lib', '/lib64', '/usr/lib64', '/lib32', '/usr/lib32']
    for triplet in TRIPLETS.get(obj['abi'], ()):
        defaults.extend(['/lib/' + triplet, '/usr/lib/' + triplet])
    dirs = [((root / str(p).lstrip('/')) if root is not None else p) for p in extras + [Path(p) for p in defaults]]
    paths = obj['search_paths']
    tag = 'runpath' if 'runpath' in paths else 'rpath' if 'rpath' in paths else None
    limited = False
    if tag:
        entries = paths[tag].split(':')
        limited = len(entries) > MAX_DIRS
        for entry in entries[:MAX_DIRS]:
            # Only literal $ORIGIN anchored to this object's directory. No
            # shell, CWD, $LIB/$PLATFORM or untrusted absolute path expansion.
            token = next((t for t in ('$ORIGIN', '${ORIGIN}') if entry == t or entry.startswith(t + '/')), None)
            if token and '$' not in entry[len(token):]:
                candidate = Path(obj['path']).parent / entry[len(token):].lstrip('/')
                try:
                    resolved = candidate.resolve(strict=False)
                except (OSError, RuntimeError, ValueError):
                    limited = True
                    continue
                if inside(resolved, root) and inside(Path(obj['path']), root):
                    dirs.append(candidate)
                    continue
            limited = True
    # Do not infer the actual search order. Canonical duplicates can be
    # removed later at inode level, including /lib -> /usr/lib aliases.
    dirs = list(dict.fromkeys(dirs))
    if len(dirs) > MAX_DIRS:
        limited = True
    return dirs[:MAX_DIRS], tag, limited


def library_report(target, *, sysroot=None, directories=()):
    """Observe direct/uniquely discovered transitive metadata; not loader resolution."""
    if not isinstance(directories, (list, tuple)) or len(directories) > MAX_EXTRAS:
        raise CompatError('추가 라이브러리 디렉터리는 최대 8개입니다.')
    extras = [absolute(p) for p in directories]
    root, root_fp = root_path(sysroot)
    path = checked_file(target, None)
    deadline = clock() + MAX_SECONDS
    try:
        initial = read_object(path)
    except (OSError, ValueError, RuntimeError) as exc:
        raise CompatError('ELF 의존성 메타데이터를 읽을 수 없습니다.') from exc
    if root is None and initial['abi'] != NATIVE.get(platform.machine().lower()):
        raise CompatError('다른 CPU의 ELF에는 명시적인 게스트 sysroot가 필요합니다.')
    evidence = {str(path): initial['identity']}
    # Distinct lookup names can resolve to the same canonical ELF (for
    # example /lib and /usr/lib on merged-usr Linux). Share parsed metadata
    # only within this report, but keep every alias as separate evidence.
    parsed = {initial['path']: initial}
    loader = {'status': 'no-pt-interp', 'path': initial['interpreter']}
    if initial['interpreter']:
        interp = initial['interpreter']
        try:
            interp = absolute(interp)
            candidate = root / str(interp).lstrip('/') if root is not None else interp
            actual = candidate.resolve(strict=True)
            if not inside(actual, root):
                raise ValueError('loader outside root')
            item = read_object(actual)
            if not inside(Path(item['identity'][0]), root) or item['abi'] != initial['abi'] or item['interpreter'] is not None:
                raise ValueError('wrong loader')
            evidence[str(candidate)] = item['identity']
            parsed[item['path']] = item
            loader = {'status': 'metadata-matched', 'path': str(candidate)}
        except (OSError, ValueError, RuntimeError):
            loader['status'] = 'unavailable-or-mismatched'
    rows, objects = [], []
    pending = deque([initial])
    visited = {initial['identity'][1:3]}
    cache = {}
    probes = 0
    limited = False
    while pending:
        if len(objects) >= MAX_OBJECTS or clock() >= deadline:
            limited = True
            break
        obj = pending.popleft()
        dirs, tag, skipped = lookup_dirs(obj, root, extras)
        objects.append({'path': obj['path'], 'path_tag': tag, 'search_paths_limited': skipped,
                        'direct_count': len(obj['libraries'])})
        for name in obj['libraries']:
            if len(rows) >= MAX_EDGES or clock() >= deadline:
                limited = True
                break
            matches, wrong, unreadable = {}, 0, 0
            complete = True
            for directory in dirs:
                if probes >= MAX_PROBES or clock() >= deadline:
                    limited, complete = True, False
                    break
                probes += 1
                if name in ('.', '..'):
                    unreadable += 1
                    break
                candidate = directory / name
                key = str(candidate)
                if key not in cache:
                    try:
                        actual = candidate.resolve(strict=True)
                        if not inside(actual, root):
                            raise ValueError('outside sysroot')
                        item = parsed.get(str(actual))
                        # A canonical name is not a file identity. Recheck the
                        # canonical entry's full fingerprint before reuse;
                        # a changed candidate must go through the normal read.
                        if item is None or canonical_stamp(actual) != item['identity']:
                            item = read_object(actual)
                        if not inside(Path(item['path']), root):
                            raise ValueError('outside sysroot')
                        evidence[key] = item['identity']
                        parsed[item['path']] = item
                        if item['elf_type'] != 3 or not item['dynamic']:
                            raise ValueError('not dynamic library')
                        cache[key] = item
                    except FileNotFoundError:
                        cache[key] = 'absent'
                    except (OSError, ValueError, RuntimeError):
                        cache[key] = 'unsupported'
                item = cache[key]
                if item == 'absent':
                    continue
                if item == 'unsupported':
                    unreadable += 1
                elif item['abi'] != initial['abi']:
                    wrong += 1
                else:
                    matches.setdefault(item['identity'][1:3], item)
            status = ('limited' if not complete else 'multiple-candidates' if len(matches) > 1 else
                      'candidate-observed' if matches else 'unreadable-or-unsupported' if unreadable else
                      'abi-mismatch-observed' if wrong else 'not-observed')
            rows.append({'object': obj['path'], 'name': name, 'status': status,
                         'candidates': sorted(m['path'] for m in matches.values()),
                         'abi_mismatch_count': wrong, 'unsupported_count': unreadable})
            if status == 'candidate-observed':
                key, item = next(iter(matches.items()))
                if key not in visited:
                    if len(visited) >= MAX_OBJECTS:
                        limited = True
                    else:
                        visited.add(key)
                        pending.append(item)
        if limited:
            break
    # A path changed during scanning invalidates the report, not only a row.
    if (root is not None and optional_fingerprint(sysroot, directory=True) != root_fp
            or any(optional_fingerprint(p) != fp for p, fp in evidence.items())):
        raise CompatError('진단 중 ELF 파일 또는 게스트 환경이 변경되었습니다.')
    limited = limited or clock() >= deadline
    counts = dict(Counter(row['status'] for row in rows))
    review = (any(row['status'] != 'candidate-observed' for row in rows)
              or any(row['abi_mismatch_count'] or row['unsupported_count'] for row in rows)
              or loader['status'] == 'unavailable-or-mismatched'
              or any(obj['search_paths_limited'] for obj in objects))
    return {'target': str(path), 'sysroot': str(root) if root else None,
            'abi': list(initial['abi']), 'loader': loader, 'objects': objects, 'dependencies': rows,
            'counts': counts, 'probes': probes, 'limited': limited,
            'status': 'limited' if limited else 'review-needed' if review else 'observed',
            'verification': 'bounded-candidates-only',
            'warning': '라이브러리 후보 관측이며 실제 로더 선택, 캐시, 심볼 버전, 전이 RPATH, dlopen 및 실행 호환성을 검증하지 않습니다.'}
