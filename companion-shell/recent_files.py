# SPDX-License-Identifier: MIT
"""Read the existing local XBEL recent-file provider, only on request."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

MAX_BYTES = 2 * 1024 * 1024
LIMIT = 20
UNSAFE_SUFFIXES = {'.desktop', '.appimage', '.sh', '.bash', '.zsh', '.fish', '.run', '.exe', '.bat', '.cmd', '.com', '.msi', '.lnk', '.url', '.service', '.py', '.pl', '.jar'}
PRIVATE = '{http://www.freedesktop.org/standards/desktop-bookmarks}private'


class RecentError(ValueError):
    pass


def database(env):
    home = Path(env.get('HOME') or str(Path.home()))
    data = Path(env.get('XDG_DATA_HOME') or '.')
    return (data if data.is_absolute() else home / '.local/share') / 'recently-used.xbel'


def local_path(uri):
    try:
        if not isinstance(uri, str) or len(uri) > 8192 or any(ord(c) < 32 for c in uri):
            return None
        parts = urlsplit(uri)
        if parts.scheme != 'file' or parts.netloc not in ('', 'localhost') or parts.query or parts.fragment:
            return None
        if re.search(r'%(?![0-9a-fA-F]{2})', parts.path):
            return None
        decoded = unquote(parts.path, errors='strict')
        if any(ord(c) < 32 or 127 <= ord(c) <= 159 or c in '\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069' for c in decoded):
            return None
        path = Path(decoded)
        if not path.is_absolute() or '..' in path.parts or decoded.startswith('//'):
            return None
        return path
    except (ValueError, UnicodeError):
        return None


def read_bookmarks(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise RecentError('최근 파일 기록을 읽지 못했습니다.') from error
    try:
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise RecentError('최근 파일 기록을 확인할 수 없습니다.')
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES or b'\0' in raw:
            raise RecentError('최근 파일 기록의 크기나 형식을 확인하세요.')
        text = raw.decode('utf-8-sig')
        if '<!DOCTYPE' in text or '<!ENTITY' in text:
            raise RecentError('지원하지 않는 최근 파일 기록 형식입니다.')
        root = ET.fromstring(text)
        if root.tag != 'xbel':
            raise RecentError('지원하지 않는 최근 파일 기록 형식입니다.')
        return root.findall('bookmark')
    except (OSError, UnicodeError, ET.ParseError) as error:
        raise RecentError('최근 파일 기록을 읽지 못했습니다.') from error


def date_of(bookmark):
    for key in ('visited', 'modified', 'added'):
        try:
            value = datetime.fromisoformat(bookmark.get(key, '').replace('Z', '+00:00'))
            if value.tzinfo is not None:
                return value.timestamp()
        except (ValueError, OverflowError, OSError):
            pass
    return 0


def search_terms(query):
    if (not isinstance(query, str) or not 0 < len(query) <= 120
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in query)):
        raise RecentError('최근 파일 검색어를 확인하세요.')
    terms = unicodedata.normalize('NFKC', query).casefold().split()
    if not terms:
        raise RecentError('파일 이름이나 폴더를 입력하세요.')
    return terms


def initial_query(term):
    # NFKC has already converted compatibility jamo to leading jamo.
    return bool(term) and all('\u1100' <= char <= '\u1112' for char in term)


def hangul_initials(name):
    # Same Unicode arithmetic as LauncherLogic.initials; ignore separators
    # and non-Hangul characters, retaining literal leading jamo as well.
    result = []
    for char in name:
        if '\uac00' <= char <= '\ud7a3':
            result.append(chr(0x1100 + (ord(char) - 0xac00) // 588))
        elif '\u1100' <= char <= '\u1112':
            result.append(char)
    return ''.join(result)


def initial_rank(name, text, terms):
    shorthand = [term for term in terms if initial_query(term)]
    if not shorthand:
        return None
    literal = [term for term in terms if not initial_query(term)]
    if not all(term in text for term in literal):
        return None
    if not literal:
        shorthand = [''.join(shorthand)]
    initials = hangul_initials(name)
    # A single consonant only starts a name, matching app search behavior.
    if not all(initials.startswith(term) if len(term) == 1 else term in initials
               for term in shorthand):
        return None
    if not all(term in name for term in literal):
        return 8
    if len(shorthand) == 1 and initials == shorthand[0]:
        return 5
    return 6 if initials.startswith(shorthand[0]) else 7


def search_rank(target, terms, phrase):
    """Prefer file names over containing folders, without changing file identity."""
    name = ' '.join(unicodedata.normalize('NFKC', target.name).casefold().split())
    stem = ' '.join(unicodedata.normalize('NFKC', target.stem).casefold().split())
    if name == phrase:
        return 0
    if stem == phrase:
        return 1
    if name.startswith(phrase):
        return 2
    if all(term in name for term in terms):
        return 3
    text = unicodedata.normalize('NFKC', str(target)).casefold()
    if all(term in text for term in terms):
        return 4
    # Direct name/path matches always outrank shorthand recovery.
    return initial_rank(name, text, terms)


def entries(path, query=None, *, properties_key=None, include_properties=False):
    terms = search_terms(query) if query is not None else []
    records = {}
    private = set()
    for item in read_bookmarks(path):
        target = local_path(item.get('href'))
        if target is None:
            continue
        if any(node.tag == PRIVATE or node.tag == 'private' for node in item.iter()):
            private.add(target)
            continue
        records[target] = max(records.get(target, float('-inf')), date_of(item))
    # Rank only explicit searches, before applying the result limit. The
    # normal recent list (including metadata) retains its existing ordering.
    phrase = ' '.join(terms)
    candidates = []
    for target, visited in records.items():
        if target in private:
            continue
        rank = search_rank(target, terms, phrase) if terms else 0
        if rank is not None:
            candidates.append((rank, -visited, str(target), target))
    rows = []
    for _, _, _, target in sorted(candidates):
        try:
            info = target.lstat()
            mode = info.st_mode
            if not stat.S_ISREG(mode) or not os.access(target, os.R_OK):
                continue
            uri = target.as_uri()
            key = hashlib.sha256(uri.encode('utf-8')).hexdigest()
            can_open = not mode & 0o111 and target.suffix.casefold() not in UNSAFE_SUFFIXES
            row = {'id': key, 'name': target.name, 'folder': str(target.parent), 'canOpen': can_open}
            if include_properties or key == properties_key:
                row['sizeBytes'] = str(info.st_size)
                row['modifiedMs'] = info.st_mtime_ns // 1_000_000
            rows.append((row, target))
        except (OSError, UnicodeError, ValueError):
            continue
        if len(rows) == LIMIT:
            break
    return rows


def list_recent(path, *, include_properties=False):
    return [row for row, _ in entries(path, include_properties=include_properties)]


def search_recent(path, query):
    # Validate even None, which entries() reserves for the old list command.
    search_terms(query)
    return [row for row, _ in entries(path, query)]


def resolve(path, key, kind, query=None):
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{64}', key) or kind not in ('file', 'folder'):
        raise RecentError('최근 파일을 다시 선택하세요.')
    for row, target in entries(path, query):
        if row['id'] == key:
            if kind == 'file' and not row['canOpen']:
                raise RecentError('이 파일은 파일 관리자에서 확인하세요.')
            return (target if kind == 'file' else target.parent).as_uri()
    raise RecentError('파일이나 기록이 바뀌었습니다. 목록을 새로 고치세요.')


def properties(path, key):
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{64}', key):
        raise RecentError('최근 파일을 다시 선택하세요.')
    for row, _ in entries(path, properties_key=key):
        if row['id'] == key:
            return {field: row[field] for field in ('id', 'sizeBytes', 'modifiedMs')}
    raise RecentError('파일이나 기록이 바뀌었습니다. 목록을 새로 고치세요.')


def main(args):
    path = database(os.environ)
    if args == ['list']:
        return {'rows': list_recent(path)}
    if args == ['list-properties']:
        return {'rows': list_recent(path, include_properties=True)}
    if len(args) == 2 and args[0] == 'properties':
        return properties(path, args[1])
    if len(args) == 3 and args[0] == 'resolve':
        return {'uri': resolve(path, args[1], args[2])}
    if len(args) == 2 and args[0] == 'search':
        return {'rows': search_recent(path, args[1])}
    if len(args) == 4 and args[0] == 'resolve-search':
        return {'uri': resolve(path, args[1], args[2], args[3])}
    raise RecentError('최근 파일 요청을 확인하세요.')


if __name__ == '__main__':
    try:
        print(json.dumps({'ok': True, 'value': main(sys.argv[1:])}, ensure_ascii=True))
    except RecentError as error:
        print(json.dumps({'ok': False, 'message': str(error)}, ensure_ascii=True))
        sys.exit(1)
