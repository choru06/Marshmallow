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


def scan_folder(value, terms, extension, budget, policy=None):
    # Reuse recent-file relevance and Korean initial matching. A relative
    # path deliberately excludes the selected root and its ancestors.
    from recent_files import search_rank
    phrase = ' '.join(terms)
    matches = []
    scanned, skipped, limited = 0, 0, False
    with scope_fd(value) as (root, root_fd, device):
        root_info = os.fstat(root_fd) if policy is not None else None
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
                                    match = (rank, name, str(target), 'folder' if is_dir else 'file')
                                    if policy is not None:
                                        match += (open_token(policy, root, root_info, chain, target, info),)
                                    matches.append(match)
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


def search_all(values, query, *, include_open=False):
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
    policy = document_open_policy() if include_open else None
    base, remainder = divmod(SEARCH_SCAN, len(roots))
    best = {}
    limited, skipped, failed = False, 0, 0
    for index, root in enumerate(roots):
        budget = base + (index < remainder)
        if not budget:
            limited = True
            continue
        try:
            matches, partial, missed = scan_folder(root, terms, extension, budget, policy)
        except FolderError:
            failed += 1
            limited = True
            continue
        limited |= partial
        skipped += missed
        for rank, name, path, kind, *details in matches:
            # Keep the best actual match and its originating registered root.
            # On equal relevance prefer the narrower explicitly saved scope.
            candidate = (rank, name, path, kind, -len(root), root)
            if path not in best or candidate < best[path][0]:
                best[path] = (candidate, details[0] if details else None)
    matches = sorted(best.values(), key=lambda match: match[0])
    rows = []
    for (_, _, path, kind, _, root), token in matches[:SEARCH_RESULTS]:
        row = {'path': path, 'kind': kind, 'root': root}
        if include_open and token is not None:
            row['openToken'] = token
        rows.append(row)
    return {'rows': rows,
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


def copy_result(value, path, kind):
    # Revalidate the selected object without opening or reading its contents.
    resolve_result(value, path, kind)
    return {'path': path, 'kind': kind}


def document_open_policy():
    # The standalone bundle contains the native app modules next to the shell.
    # Do not duplicate the file manager's allowlist or content policy.
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        from apps.native import files_open
        return files_open
    except ImportError:
        return None


def open_token(policy, root, root_info, chain, target, info):
    if policy is None or not policy.open_candidate(str(target), info.st_mode):
        return None
    import hashlib
    identity = (str(root), root_info.st_dev, root_info.st_ino, tuple(chain), str(target),
                info.st_mode, policy.file_identity(info))
    return hashlib.sha256(repr(identity).encode('utf-8')).hexdigest()


def open_result(value, path, token):
    policy = document_open_policy()
    if policy is None or not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{64}', token):
        raise FolderError('기본 앱으로 열 수 없습니다. 다시 검색하세요.')
    target = checked_path(path)
    if str(target) != path:
        raise FolderError('검색 결과를 다시 선택하세요.')
    try:
        with scope_fd(value) as (root, root_fd, device):
            parts = target.relative_to(root).parts
            if not parts or len(parts) > SEARCH_DEPTH + 1 or any(part.startswith('.') for part in parts):
                raise FolderError('검색 결과를 다시 선택하세요.')
            root_info = os.fstat(root_fd)
            chain = []
            parent_fd = os.dup(root_fd)
            try:
                for part in parts[:-1]:
                    child = os.open(part, DIRECTORY_FLAGS, dir_fd=parent_fd)
                    os.close(parent_fd)
                    parent_fd = child
                    info = os.fstat(parent_fd)
                    if info.st_dev != device:
                        raise FolderError('검색 폴더의 파일 시스템이 변경되었습니다.')
                    chain.append((part, info.st_dev, info.st_ino))
                info = os.stat(parts[-1], dir_fd=parent_fd, follow_symlinks=False)
                if info.st_dev != device or open_token(policy, root, root_info, chain, target, info) != token:
                    raise FolderError('파일이 변경되었거나 지원하지 않는 형식입니다. 다시 검색하세요.')
                expected = policy.file_identity(info)
                policy.validate_open(path, expected, dir_fd=parent_fd)
                with scope_fd(value) as (_, current_root, _):
                    current = os.fstat(current_root)
                    if (current.st_dev, current.st_ino) != (root_info.st_dev, root_info.st_ino):
                        raise FolderError('검색 폴더가 변경되었습니다. 다시 검색하세요.')
                    with search_directory_fd(current_root, chain) as current_parent:
                        current_file = os.stat(parts[-1], dir_fd=current_parent, follow_symlinks=False)
                        if open_token(policy, root, current, chain, target, current_file) != token:
                            raise FolderError('파일이 변경되었습니다. 다시 검색하세요.')
                return {'path': path, 'uri': target.as_uri(), 'openToken': token}
            finally:
                os.close(parent_fd)
    except FolderError:
        raise
    except (OSError, ValueError, UnicodeError) as error:
        raise FolderError('파일 형식 또는 상태를 확인하지 못했습니다. 다시 검색하세요.') from error


def preview_result(value, path):
    # Only a single explicitly selected scoped file is decoded. Reuse the
    # existing recent-file decoders, not the recent-history membership check.
    import recent_files as recent
    target = checked_path(path)
    if str(target) != path:
        raise FolderError('검색 결과를 다시 선택하세요.')
    suffix = target.suffix.casefold()
    text = suffix in ('.txt', '.md', '.csv', '.log')
    image = suffix in ('.png', '.jpg', '.jpeg', '.webp')
    pdf = suffix == '.pdf'
    if not (text or image or pdf):
        raise FolderError('이 파일은 미리 볼 수 없습니다.')
    try:
        with scope_fd(value) as (root, root_fd, device):
            parts = target.relative_to(root).parts
            if (not parts or len(parts) > SEARCH_DEPTH + 1
                    or any(part.startswith('.') for part in parts)):
                raise FolderError('검색 결과를 다시 선택하세요.')
            root_info = os.fstat(root_fd)
            chain = []
            parent_fd = os.dup(root_fd)
            try:
                for part in parts[:-1]:
                    child = os.open(part, DIRECTORY_FLAGS, dir_fd=parent_fd)
                    os.close(parent_fd)
                    parent_fd = child
                    info = os.fstat(parent_fd)
                    if info.st_dev != device:
                        raise FolderError('검색 폴더의 파일 시스템이 변경되었습니다.')
                    chain.append((part, info.st_dev, info.st_ino))
                before = os.stat(parts[-1], dir_fd=parent_fd, follow_symlinks=False)
                if (not stat.S_ISREG(before.st_mode) or before.st_dev != device
                        or before.st_mode & 0o111):
                    raise FolderError('이 파일은 미리 볼 수 없습니다.')
                if (image or pdf) and before.st_size > 16 * 1024 * 1024:
                    raise FolderError('파일이 너무 큽니다. 포함 폴더에서 확인하세요.')
                fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                             dir_fd=parent_fd)
                with os.fdopen(fd, 'rb') as stream:
                    signature = recent.preview_signature(before)
                    if recent.preview_signature(os.fstat(stream.fileno())) != signature:
                        raise FolderError('파일 상태가 바뀌었습니다. 다시 검색하세요.')
                    preview = (recent.text_preview(stream) if text else recent.pdf_preview(stream)
                               if pdf else recent.image_preview(stream, suffix))
                    # Reopen the original root and chain after decoding. A
                    # retained parent FD alone cannot detect a renamed parent.
                    with scope_fd(value) as (_, current_root, _):
                        current = os.fstat(current_root)
                        if (current.st_dev, current.st_ino) != (root_info.st_dev, root_info.st_ino):
                            raise FolderError('검색 폴더가 변경되었습니다. 다시 검색하세요.')
                        with search_directory_fd(current_root, chain) as current_parent:
                            current_file = os.stat(parts[-1], dir_fd=current_parent, follow_symlinks=False)
                            if (recent.preview_signature(current_file) != signature
                                    or recent.preview_signature(os.fstat(stream.fileno())) != signature):
                                raise FolderError('파일 상태가 바뀌었습니다. 다시 검색하세요.')
                    return {'path': path, **preview}
            finally:
                os.close(parent_fd)
    except FolderError:
        raise
    except recent.RecentError as error:
        raise FolderError(str(error)) from error
    except (OSError, ValueError, UnicodeError) as error:
        raise FolderError('파일을 미리 볼 수 없습니다. 다시 검색하세요.') from error


def main(args):
    if len(args) == 4 and args[0] == 'open-result':
        return open_result(args[1], args[2], args[3])
    if len(args) >= 3 and args[0] == 'search-all-open':
        return search_all(args[2:], args[1], include_open=True)
    if len(args) == 4 and args[0] == 'copy-result':
        return copy_result(args[1], args[2], args[3])
    if len(args) == 3 and args[0] == 'preview-result':
        return preview_result(args[1], args[2])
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
