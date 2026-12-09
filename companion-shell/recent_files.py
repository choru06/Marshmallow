# SPDX-License-Identifier: MIT
"""Read the existing local XBEL recent-file provider, only on request."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import unicodedata
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

MAX_BYTES = 2 * 1024 * 1024
LIMIT = 20
UNSAFE_SUFFIXES = {'.desktop', '.appimage', '.sh', '.bash', '.zsh', '.fish', '.run', '.exe', '.bat', '.cmd', '.com', '.msi', '.lnk', '.url', '.service', '.py', '.pl', '.jar'}
PRIVATE = '{http://www.freedesktop.org/standards/desktop-bookmarks}private'
URI_CONTROLS = re.compile(r'[\x00-\x1f]')
PATH_CONTROLS = re.compile(r'[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]')
BAD_PERCENT = re.compile(r'%(?![0-9a-fA-F]{2})')


class RecentError(ValueError):
    pass


def database(env):
    home = Path(env.get('HOME') or str(Path.home()))
    data = Path(env.get('XDG_DATA_HOME') or '.')
    return (data if data.is_absolute() else home / '.local/share') / 'recently-used.xbel'


def local_path(uri):
    try:
        if not isinstance(uri, str) or len(uri) > 8192 or URI_CONTROLS.search(uri):
            return None
        parts = urlsplit(uri)
        if parts.scheme != 'file' or parts.netloc not in ('', 'localhost') or parts.query or parts.fragment:
            return None
        if BAD_PERCENT.search(parts.path):
            return None
        decoded = unquote(parts.path, errors='strict')
        if PATH_CONTROLS.search(decoded):
            return None
        path = Path(decoded)
        if not path.is_absolute() or '..' in path.parts or decoded.startswith('//'):
            return None
        return path
    except (ValueError, UnicodeError):
        return None


def _read_bookmark_snapshot(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return [], None
    except OSError as error:
        raise RecentError('최근 파일 기록을 읽지 못했습니다.') from error
    try:
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise RecentError('최근 파일 기록을 확인할 수 없습니다.')
            # The observed size is a hint, not a replacement for the byte limit.
            raw = stream.read(min(info.st_size, MAX_BYTES) + 1)
            if len(raw) > info.st_size and len(raw) <= MAX_BYTES:
                raw += stream.read(MAX_BYTES + 1 - len(raw))
            if preview_signature(info) != preview_signature(os.fstat(stream.fileno())):
                raise RecentError('최근 파일 기록이 변경되었습니다. 다시 시도하세요.')
        if len(raw) > MAX_BYTES or b'\0' in raw:
            raise RecentError('최근 파일 기록의 크기나 형식을 확인하세요.')
        text = raw.decode('utf-8-sig')
        if '<!DOCTYPE' in text or '<!ENTITY' in text:
            raise RecentError('지원하지 않는 최근 파일 기록 형식입니다.')
        root = ET.fromstring(text)
        if root.tag != 'xbel':
            raise RecentError('지원하지 않는 최근 파일 기록 형식입니다.')
        # Atomic replacement can leave a perfectly readable but obsolete inode.
        # In particular, never publish a pre-replacement privacy decision.
        if preview_signature(info) != preview_signature(path.lstat()):
            raise RecentError('최근 파일 기록이 변경되었습니다. 다시 시도하세요.')
        return root.findall('bookmark'), preview_signature(info)
    except (OSError, UnicodeError, ET.ParseError) as error:
        raise RecentError('최근 파일 기록을 읽지 못했습니다.') from error


def read_bookmarks(path):
    return _read_bookmark_snapshot(path)[0]


def _verify_bookmark_snapshot(path, expected):
    try:
        current = preview_signature(path.lstat())
    except FileNotFoundError:
        current = None
    except OSError as error:
        raise RecentError('최근 파일 기록을 확인하지 못했습니다.') from error
    if current != expected:
        raise RecentError('최근 파일 기록이 변경되었습니다. 다시 시도하세요.')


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


def initial_terms(terms):
    shorthand, literal = [], []
    for term in terms:
        (shorthand if initial_query(term) else literal).append(term)
    if shorthand and not literal:
        shorthand = [''.join(shorthand)]
    return tuple(shorthand), tuple(literal)


def initial_rank(name, text, terms):
    return _initial_rank(name, text, *initial_terms(terms))


def _initial_rank(name, text, shorthand, literal):
    if not shorthand or not all(term in text for term in literal):
        return None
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


def search_rank(target, terms, phrase, *, allow_initials=True, initials_plan=None, relative_parent=None):
    """Prefer file names over containing folders, without changing file identity."""
    name = ' '.join(unicodedata.normalize('NFKC', target.name).casefold().split())
    if name == phrase:
        return 0
    if name.startswith(phrase):
        # A pathlib stem is a prefix ending before an ASCII dot. The
        # separator cannot compose with the preceding Unicode characters;
        # normalization/casefold/space folding preserve the prefix.
        stem = ' '.join(unicodedata.normalize('NFKC', target.stem).casefold().split())
        return 1 if stem == phrase else 2
    if all(term in name for term in terms):
        return 3
    path = str(target) if relative_parent is None else relative_parent + target.name
    text = unicodedata.normalize('NFKC', path).casefold()
    if all(term in text for term in terms):
        return 4
    # Direct name/path matches always outrank shorthand recovery.
    if not allow_initials:
        return None
    if initials_plan is None:
        return initial_rank(name, text, terms)
    return _initial_rank(name, text, *initials_plan)


def prepare_search_rank(terms, phrase, *, allow_initials=True):
    """Reuse query-only work for the lifetime of a single search."""
    terms = tuple(terms)
    plan = initial_terms(terms) if allow_initials else None

    def rank(target, *, relative_parent=None):
        return search_rank(target, terms, phrase, allow_initials=allow_initials,
                           initials_plan=plan, relative_parent=relative_parent)
    return rank


def _iter_entries(path, query=None, *, properties_key=None, include_properties=False, selected_key=None):
    terms = search_terms(query) if query is not None else []
    phrase = ' '.join(terms)
    rank_target = prepare_search_rank(terms, phrase,
                                      allow_initials=any(initial_query(term) for term in terms)) if terms else None
    records = {}
    private = set()
    bookmarks, provider = _read_bookmark_snapshot(path)
    for item in bookmarks:
        target = local_path(item.get('href'))
        if target is None or target in private:
            continue
        if any(node.tag == PRIVATE or node.tag == 'private' for node in item.iter()):
            private.add(target)
            continue
        if terms:
            if target in records:
                previous = records[target]
                if previous is not None:
                    rank, visited = previous
                    records[target] = (rank, max(visited, date_of(item)))
            else:
                rank = rank_target(target)
                records[target] = None if rank is None else (rank, date_of(item))
        else:
            records[target] = max(records.get(target, float('-inf')), date_of(item))
    # Read every bookmark before exposing results, so a late private duplicate
    # wins. Keep the normal listing's chronological order.
    if terms:
        candidates = [(value[0], -value[1], str(target), target)
                      for target, value in records.items()
                      if value is not None and target not in private]
    else:
        candidates = [(0, -visited, str(target), target)
                      for target, visited in records.items() if target not in private]
    count = 0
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
        except (OSError, UnicodeError, ValueError):
            continue
        # Selected actions may stop the iterator at this row. Check the
        # exact provider observation that authorized it after target I/O.
        if key == selected_key:
            _verify_bookmark_snapshot(path, provider)
        yield row, target
        count += 1
        if count == LIMIT:
            break
    # Bulk callers publish only after collecting the entire bounded result.
    _verify_bookmark_snapshot(path, provider)


def entries(path, query=None, *, properties_key=None, include_properties=False):
    return list(_iter_entries(path, query, properties_key=properties_key,
                              include_properties=include_properties))


def list_recent(path, *, include_properties=False):
    return [row for row, _ in entries(path, include_properties=include_properties)]


def search_recent(path, query):
    # Validate even None, which entries() reserves for the old list command.
    search_terms(query)
    return [row for row, _ in entries(path, query)]


def resolve(path, key, kind, query=None):
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{64}', key) or kind not in ('file', 'folder'):
        raise RecentError('최근 파일을 다시 선택하세요.')
    for row, target in _iter_entries(path, query, selected_key=key):
        if row['id'] == key:
            if kind == 'file' and not row['canOpen']:
                raise RecentError('이 파일은 파일 관리자에서 확인하세요.')
            return (target if kind == 'file' else target.parent).as_uri()
    raise RecentError('파일이나 기록이 바뀌었습니다. 목록을 새로 고치세요.')


def properties(path, key):
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{64}', key):
        raise RecentError('최근 파일을 다시 선택하세요.')
    for row, _ in _iter_entries(path, properties_key=key, selected_key=key):
        if row['id'] == key:
            return {field: row[field] for field in ('id', 'sizeBytes', 'modifiedMs')}
    raise RecentError('파일이나 기록이 바뀌었습니다. 목록을 새로 고치세요.')


def preview_signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def text_preview(stream):
    import codecs
    raw = stream.read(8193)
    truncated = len(raw) > 8192
    text = codecs.getincrementaldecoder('utf-8-sig')().decode(raw[:8192], final=not truncated)
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    if re.search(r'[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]', text):
        raise RecentError('일반 UTF-8 텍스트 파일만 미리 볼 수 있습니다.')
    clipped = '\n'.join(text[:2048].split('\n')[:24])
    return {'kind': 'text', 'text': clipped, 'truncated': truncated or clipped != text}


def image_preview(stream, suffix):
    import base64
    import io
    try:
        from PIL import Image, ImageOps
    except ImportError as error:
        raise RecentError('이미지 미리보기에는 Pillow가 필요합니다. 파일을 직접 여세요.') from error
    formats = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.webp': 'WEBP'}
    try:
        with Image.open(stream, formats=[formats[suffix]]) as source:
            if source.width * source.height > 12_000_000 or source.width <= 0 or source.height <= 0:
                raise RecentError('이미지가 너무 큽니다. 파일을 직접 여세요.')
            if source.format == 'JPEG':
                # As in session_extras.image_palette, thumbnail before EXIF
                # transpose to permit JPEG decoder-level downsampling. Keep
                # the original oriented dimensions for the preview metadata.
                width, height = source.size
                if source.getexif().get(274) in (5, 6, 7, 8):
                    width, height = height, width
                source.thumbnail((320, 320))
                oriented = ImageOps.exif_transpose(source)
            else:
                # EXIF transpose copies even when no orientation is applied.
                # Load first (PNG metadata may arrive after IDAT), then reuse
                # the private decoded image when no transform is needed.
                source.load()
                oriented = (ImageOps.exif_transpose(source)
                            if source.getexif().get(274, 1) in {2, 3, 4, 5, 6, 7, 8}
                            else source)
                width, height = oriented.size
                oriented.thumbnail((320, 320))
            # New pixels only: never forward source EXIF, ICC, comments or URLs.
            clean = Image.new('RGBA', oriented.size)
            clean.paste(oriented.convert('RGBA'))
            buffer = io.BytesIO()
            clean.save(buffer, format='PNG')
            data = buffer.getvalue()
            if len(data) > 512 * 1024:
                raise RecentError('미리보기 크기를 초과했습니다. 파일을 직접 여세요.')
            return {'kind': 'image', 'png': base64.b64encode(data).decode('ascii'),
                    'width': width, 'height': height}
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError) as error:
        if isinstance(error, RecentError):
            raise
        raise RecentError('이미지를 미리 볼 수 없습니다. 파일을 직접 여세요.') from error


def limit_pdf_renderer():
    # The CLI helper is single-threaded. Bound the child before executing
    # Poppler, without changing limits for the shell or the Python parent.
    import resource
    for key, limit in ((resource.RLIMIT_AS, 512 * 1024 * 1024),
                       (resource.RLIMIT_CPU, 2),
                       (resource.RLIMIT_FSIZE, 512 * 1024),
                       (resource.RLIMIT_CORE, 0)):
        soft, hard = resource.getrlimit(key)
        bound = min([limit] + [value for value in (soft, hard) if value != resource.RLIM_INFINITY])
        resource.setrlimit(key, (bound, bound))


def pdf_preview(stream):
    import base64
    import struct
    import tempfile
    if os.pread(stream.fileno(), 5, 0) != b'%PDF-':
        raise RecentError('PDF 형식을 확인할 수 없습니다. 파일을 직접 여세요.')
    os.lseek(stream.fileno(), 0, os.SEEK_SET)
    try:
        # Pass the already validated descriptor as stdin, never a path or
        # command from the document. Limit output even before reading it.
        with tempfile.TemporaryFile() as output:
            subprocess.run(['pdftoppm', '-f', '1', '-l', '1', '-scale-to', '320',
                            '-singlefile', '-png', '-'], stdin=stream, stdout=output,
                           stderr=subprocess.DEVNULL, check=True, timeout=3,
                           preexec_fn=limit_pdf_renderer)
            output.seek(0)
            data = output.read(512 * 1024 + 1)
    except FileNotFoundError as error:
        raise RecentError('PDF 미리보기 도구가 없습니다. 파일을 직접 여세요.') from error
    except (OSError, subprocess.SubprocessError) as error:
        raise RecentError('PDF를 미리 볼 수 없습니다. 파일을 직접 여세요.') from error
    if (not 33 <= len(data) <= 512 * 1024
            or not data.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
            or not data.endswith(b'\x00\x00\x00\x00IEND\xaeB`\x82')):
        raise RecentError('PDF 미리보기를 확인하지 못했습니다. 파일을 직접 여세요.')
    width, height = struct.unpack('>II', data[16:24])
    if not (1 <= width <= 320 and 1 <= height <= 320):
        raise RecentError('PDF 미리보기 크기를 확인하지 못했습니다. 파일을 직접 여세요.')
    return {'kind': 'pdf', 'png': base64.b64encode(data).decode('ascii'),
            'width': width, 'height': height}


def provider_signature(path):
    try:
        return preview_signature(path.lstat())
    except FileNotFoundError:
        return None
    except OSError as error:
        raise RecentError('최근 파일 기록을 확인하지 못했습니다.') from error


def preview(path, key):
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{64}', key):
        raise RecentError('최근 파일을 다시 선택하세요.')
    provider = provider_signature(path)
    for row, target in _iter_entries(path, selected_key=key):
        if row['id'] != key:
            continue
        # The authorization comes from the provider, not just the file inode.
        if provider_signature(path) != provider:
            raise RecentError('최근 파일 기록이 변경되었습니다. 다시 시도하세요.')
        suffix = target.suffix.casefold()
        text_kind = suffix in ('.txt', '.md', '.csv', '.log')
        image_kind = suffix in ('.png', '.jpg', '.jpeg', '.webp')
        pdf_kind = suffix == '.pdf'
        if not row['canOpen'] or not (text_kind or image_kind or pdf_kind):
            raise RecentError('이 파일은 미리 볼 수 없습니다. 파일을 직접 여세요.')
        try:
            before = target.lstat()
            if not stat.S_ISREG(before.st_mode) or before.st_mode & 0o111:
                raise RecentError('파일 상태가 바뀌었습니다. 다시 확인하세요.')
            # Pin the object without opening it for I/O (as in the native
            # file browser). A replacement FIFO/device must never be opened
            # for reading just to discover that the identity changed.
            signature = preview_signature(before)
            pinned = os.open(target, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                if preview_signature(os.fstat(pinned)) != signature:
                    raise RecentError('파일 상태가 바뀌었습니다. 다시 확인하세요.')
                if image_kind and before.st_size > 16 * 1024 * 1024:
                    raise RecentError('이미지가 너무 큽니다. 파일을 직접 여세요.')
                if pdf_kind and before.st_size > 16 * 1024 * 1024:
                    raise RecentError('PDF가 너무 큽니다. 파일을 직접 여세요.')
                fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
                with os.fdopen(fd, 'rb') as stream:
                    if preview_signature(os.fstat(stream.fileno())) != signature:
                        raise RecentError('파일 상태가 바뀌었습니다. 다시 확인하세요.')
                    if text_kind:
                        value = text_preview(stream)
                    elif pdf_kind:
                        value = pdf_preview(stream)
                    else:
                        value = image_preview(stream, suffix)
                    if (preview_signature(os.fstat(stream.fileno())) != signature
                            or preview_signature(target.lstat()) != signature):
                        raise RecentError('파일 상태가 바뀌었습니다. 다시 확인하세요.')
                    # Rendering can take seconds. A provider replacement may
                    # have removed the entry or marked it private meanwhile.
                    if provider_signature(path) != provider:
                        raise RecentError('최근 파일 기록이 변경되었습니다. 다시 시도하세요.')
                    return {'id': key, **value}
            finally:
                os.close(pinned)
        except (OSError, UnicodeError) as error:
            raise RecentError('파일을 미리 볼 수 없습니다. 파일을 직접 여세요.') from error
    raise RecentError('파일이나 기록이 바뀌었습니다. 목록을 새로 고치세요.')


def reveal(path, key):
    """Ask the session file manager to select a recent item, never open it."""
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{64}', key):
        raise RecentError('최근 파일을 다시 선택하세요.')
    for row, target in _iter_entries(path, selected_key=key):
        if row['id'] != key:
            continue
        # ShowItems selects the URI in its parent folder, including executables;
        # unlike the default opener it does not launch the file itself.
        try:
            subprocess.run(
                ['busctl', '--user', '--timeout=3s', '--allow-interactive-authorization=no',
                 'call', 'org.freedesktop.FileManager1', '/org/freedesktop/FileManager1',
                 'org.freedesktop.FileManager1', 'ShowItems', 'ass', '1', target.as_uri(), ''],
                check=True, timeout=4, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as error:
            # A timeout does not prove that the request was not delivered.
            # Never retry automatically or substitute the file's default opener.
            raise RecentError('파일 선택 요청을 확인하지 못했습니다. 폴더 열기를 이용하세요.') from error
        return {'id': key, 'requested': True}
    raise RecentError('파일이나 기록이 바뀌었습니다. 목록을 새로 고치세요.')


def main(args):
    path = database(os.environ)
    if args == ['list']:
        return {'rows': list_recent(path)}
    if args == ['list-properties']:
        return {'rows': list_recent(path, include_properties=True)}
    if len(args) == 2 and args[0] == 'preview':
        return preview(path, args[1])
    if len(args) == 2 and args[0] == 'reveal':
        return reveal(path, args[1])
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
