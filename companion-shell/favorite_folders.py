# SPDX-License-Identifier: MIT
"""Validate explicitly chosen local directories before saving or opening them."""
from collections import deque
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata


class FolderError(ValueError):
    pass


def checked_path(value):
    if (not isinstance(value, str) or not value.startswith('/') or value.startswith('//')
            or len(value) > 4096 or re.search(r'[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]', value)):
        raise FolderError('로컬 폴더의 절대 경로를 확인하세요.')
    value = value.rstrip('/') or '/'
    if '//' in value or any(part in ('.', '..') for part in value.split('/')):
        raise FolderError('로컬 폴더의 절대 경로를 확인하세요.')
    try:
        if len(value.encode('utf-8')) > 4096:
            raise FolderError('폴더 경로가 너무 깁니다.')
    except UnicodeError as error:
        raise FolderError('폴더 경로를 확인하세요.') from error
    return Path(value)


def directory(value):
    path = checked_path(value)
    try:
        target = path.resolve(strict=True)
        checked_path(str(target))
        if not target.is_dir() or not os.access(target, os.R_OK | os.X_OK):
            raise FolderError('읽을 수 있는 폴더를 선택하세요.')
        return target
    except (OSError, RuntimeError) as error:
        raise FolderError('폴더를 확인할 수 없습니다. 연결 상태나 경로를 확인하세요.') from error


def validate(value):
    return {'path': str(directory(value))}


def resolve(value):
    target = directory(value)
    if str(target) != value:
        raise FolderError('폴더 경로가 변경되었습니다. 즐겨찾기를 다시 등록하세요.')
    return {'uri': target.as_uri()}


SEARCH_SCAN = 4096
SEARCH_RESULTS = 40
SEARCH_DEPTH = 16
SEARCH_ROOTS = 20
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def search_terms(query):
    if (not isinstance(query, str) or len(query) > 120
            or any(unicodedata.category(c).startswith('C') for c in query)):
        raise FolderError('검색어를 확인하세요.')
    terms = unicodedata.normalize('NFKC', query).casefold().split()
    if not terms:
        raise FolderError('검색어를 입력하세요.')
    # One explicit final-extension filter; an extension-only query is valid.
    extension = None
    literals = []
    for term in terms:
        if not term.startswith('ext:'):
            literals.append(term)
            continue
        suffix = term[4:]
        if suffix.startswith('.'):
            suffix = suffix[1:]
        if extension is not None or not re.fullmatch(r'[a-z0-9][a-z0-9_+-]{0,15}', suffix):
            raise FolderError('확장자는 ext:blend처럼 하나만 입력하세요.')
        extension = '.' + suffix
    return literals, extension


@contextmanager
def scope_fd(value):
    root = directory(value)
    if str(root) != value:
        raise FolderError('폴더 경로가 변경되었습니다. 즐겨찾기를 다시 등록하세요.')
    # Open each component relative to an already opened directory. Do not
    # follow a symlink introduced between the canonical check and traversal.
    fd = None
    try:
        fd = os.open('/', DIRECTORY_FLAGS)
        for part in root.parts[1:]:
            child = os.open(part, DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield root, fd, os.fstat(fd).st_dev
    except OSError as error:
        raise FolderError('폴더를 확인하지 못했습니다. 다시 검색하세요.') from error
    finally:
        if fd is not None:
            os.close(fd)


@contextmanager
def search_directory_fd(root_fd, chain):
    # A queued directory may have been replaced since it was discovered.
    # Reopen relative to the pinned root, checking each ancestor's identity
    # without keeping a descriptor for every pending directory.
    fd = os.dup(root_fd)
    try:
        for name, device, inode in chain:
            child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != (device, inode):
                raise FolderError('검색 폴더가 변경되었습니다. 다시 검색하세요.')
        yield fd
    finally:
        os.close(fd)


def scan_folder(value, terms, extension, budget):
    # Reuse recent-file relevance and Korean initial matching. A relative
    # path deliberately excludes the selected root and its ancestors.
    from recent_files import search_rank
    phrase = ' '.join(terms)
    matches = []
    scanned, skipped, limited = 0, 0, False
    with scope_fd(value) as (root, root_fd, device):
        # Spend the bounded scan budget on nearby names before descending
        # into deep trees. Queue only directories already counted by the scan.
        pending = deque([(root, ())])
        while pending:
            if scanned >= budget:
                limited = True
                break
            parent, chain = pending.popleft()
            try:
                with search_directory_fd(root_fd, chain) as fd, os.scandir(fd) as entries:
                    for entry in entries:
                        if scanned >= budget:
                            limited = True
                            break
                        scanned += 1
                        if entry.name.startswith('.'):
                            continue
                        target = parent / entry.name
                        try:
                            checked_path(str(target))
                            info = entry.stat(follow_symlinks=False)
                            is_dir = stat.S_ISDIR(info.st_mode)
                            if info.st_dev != device:
                                limited = True
                                continue
                            if not is_dir and not stat.S_ISREG(info.st_mode):
                                continue
                            name = unicodedata.normalize('NFKC', entry.name).casefold()
                            suffix = unicodedata.normalize('NFKC', target.suffix).casefold()
                            if extension is None or (not is_dir and suffix == extension):
                                rank = search_rank(target.relative_to(root), terms, phrase) if terms else 0
                                if rank is not None:
                                    matches.append((rank, name, str(target), 'folder' if is_dir else 'file'))
                            if is_dir:
                                if len(chain) >= SEARCH_DEPTH:
                                    limited = True
                                    continue
                                pending.append((target, chain + ((entry.name, info.st_dev, info.st_ino),)))
                        except (FolderError, OSError):
                            skipped += 1
            except (FolderError, OSError):
                skipped += 1
    return matches, limited, skipped


def search_folder(value, query):
    terms, extension = search_terms(query)
    matches, limited, skipped = scan_folder(value, terms, extension, SEARCH_SCAN)
    matches.sort()
    return {'rows': [{'path': path, 'kind': kind} for _, _, path, kind in matches[:SEARCH_RESULTS]],
            'limited': limited or len(matches) > SEARCH_RESULTS, 'skipped': skipped}


def search_all(values, query):
    terms, extension = search_terms(query)
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= SEARCH_ROOTS:
        raise FolderError('등록된 검색 폴더를 확인하세요.')
    roots = []
    for value in values:
        if str(checked_path(value)) != value or value in roots:
            raise FolderError('등록된 검색 폴더를 확인하세요.')
        roots.append(value)
    # Share one global scan budget. Each root gets its own slice so a large
    # first folder cannot exhaust the allowance of later projects.
    base, remainder = divmod(SEARCH_SCAN, len(roots))
    best = {}
    limited, skipped, failed = False, 0, 0
    for index, root in enumerate(roots):
        budget = base + (index < remainder)
        if not budget:
            limited = True
            continue
        try:
            matches, partial, missed = scan_folder(root, terms, extension, budget)
        except FolderError:
            failed += 1
            limited = True
            continue
        limited |= partial
        skipped += missed
        for rank, name, path, kind in matches:
            # Keep the best actual match and its originating registered root.
            # On equal relevance prefer the narrower explicitly saved scope.
            candidate = (rank, name, path, kind, -len(root), root)
            if path not in best or candidate < best[path]:
                best[path] = candidate
    matches = sorted(best.values())
    return {'rows': [{'path': path, 'kind': kind, 'root': root}
                     for _, _, path, kind, _, root in matches[:SEARCH_RESULTS]],
            'limited': limited or len(matches) > SEARCH_RESULTS,
            'skipped': skipped, 'failedRoots': failed}


def resolve_result(value, path, kind):
    if kind not in ('file', 'folder'):
        raise FolderError('검색 결과를 다시 선택하세요.')
    target = checked_path(path)
    if str(target) != path:
        raise FolderError('검색 결과를 다시 선택하세요.')
    with scope_fd(value) as (root, root_fd, device):
        try:
            parts = target.relative_to(root).parts
        except ValueError as error:
            raise FolderError('검색 폴더 밖의 경로입니다.') from error
        if (not parts or len(parts) > SEARCH_DEPTH + 1
                or any(part.startswith('.') for part in parts)):
            raise FolderError('검색 결과를 다시 선택하세요.')
        fd = os.dup(root_fd)
        try:
            for part in parts[:-1]:
                child = os.open(part, DIRECTORY_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
                if os.fstat(fd).st_dev != device:
                    raise FolderError('검색 폴더의 파일 시스템이 변경되었습니다.')
            info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
            expected = stat.S_ISDIR if kind == 'folder' else stat.S_ISREG
            if info.st_dev != device or not expected(info.st_mode):
                raise FolderError('검색 결과가 변경되었습니다. 다시 검색하세요.')
            folder = target if kind == 'folder' else target.parent
            return {'uri': folder.as_uri()}
        finally:
            os.close(fd)


def main(args):
    if len(args) >= 3 and args[0] == 'search-all':
        return search_all(args[2:], args[1])
    if len(args) == 3 and args[0] == 'search':
        return search_folder(args[1], args[2])
    if len(args) == 4 and args[0] == 'resolve-result':
        return resolve_result(args[1], args[2], args[3])
    if len(args) == 2 and args[0] == 'validate':
        return validate(args[1])
    if len(args) == 2 and args[0] == 'resolve':
        return resolve(args[1])
    raise FolderError('폴더 요청을 확인하세요.')


if __name__ == '__main__':
    try:
        print(json.dumps({'ok': True, 'value': main(sys.argv[1:])}, ensure_ascii=True))
    except FolderError as error:
        print(json.dumps({'ok': False, 'message': str(error)}, ensure_ascii=True))
        sys.exit(1)
