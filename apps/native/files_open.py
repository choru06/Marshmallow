"""Conservative, bounded document-open validation for the native file browser."""
import codecs
import os
import re
import stat
from pathlib import Path

from .files_preview import document_suffix, file_identity, read_exact
from .files_blend_compressed import validate_compressed_blend
from .files_blend_preview import parse_header

# Opening a document also rejects DEL/C1 controls, unlike text preview.
UNSAFE_TEXT = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')
PREFIX_LIMIT = 4096
TEXT_SUFFIXES = frozenset({'.txt', '.md', '.markdown', '.csv', '.log', '.obj'})
ZIP_SUFFIXES = frozenset({'.docx', '.xlsx', '.pptx', '.odt', '.ods', '.odp'})
SIGNATURES = {
    '.pdf': (b'%PDF-',), '.png': (b'\x89PNG\r\n\x1a\n',),
    '.jpg': (b'\xff\xd8\xff',), '.jpeg': (b'\xff\xd8\xff',),
    '.gif': (b'GIF87a', b'GIF89a'), '.blend': (b'BLENDER',),
    '.glb': (b'glTF',), '.flac': (b'fLaC',), '.ogg': (b'OggS',),
    '.mkv': (b'\x1a\x45\xdf\xa3',), '.webm': (b'\x1a\x45\xdf\xa3',),
}
OPEN_SUFFIXES = TEXT_SUFFIXES | ZIP_SUFFIXES | SIGNATURES.keys() | {'.webp', '.wav', '.mp4', '.mov'}


# The same control and bidi code points as the original per-character check.
UNSAFE_PATH = re.compile(r'[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]')


def _safe_candidate_path(path):
    return (isinstance(path, str) and os.path.isabs(path)
            and UNSAFE_PATH.search(path) is None)


def startup_directory(path):
    """Validate a desktop %f argument before handing it to the QML browser."""
    from .files_places import validate_path

    if not _safe_candidate_path(path) or path.startswith('//'):
        raise ValueError('invalid local directory')
    validate_path(path.rstrip('/') or '/')
    directory = Path(path).resolve(strict=True)
    if not _safe_candidate_path(str(directory)) or not directory.is_dir():
        raise ValueError('invalid directory target')
    return validate_path(str(directory))


def _open_suffix_allowed(suffix, mode):
    return not mode & 0o111 and suffix in OPEN_SUFFIXES


def open_candidate(path, mode):
    return (_safe_candidate_path(path) and stat.S_ISREG(mode)
            and not mode & 0o111 and _open_suffix_allowed(document_suffix(path), mode))


def supported_prefix(suffix, data, truncated):
    if suffix in TEXT_SUFFIXES:
        try:
            text = codecs.getincrementaldecoder('utf-8-sig')().decode(data, final=not truncated)
        except UnicodeError:
            return False
        if UNSAFE_TEXT.search(text):
            return False
        folded = text.lstrip().casefold()
        return (not folded.startswith(('#!', '<html', '<!doctype html', '<?xml', '<svg'))
                and '[desktop entry]' not in folded and '[desktop action' not in folded)
    if suffix in ZIP_SUFFIXES:
        return data.startswith(b'PK\x03\x04')
    if suffix == ".blend":
        def read(offset, count):
            chunk = data[offset:offset + count]
            if len(chunk) != count:
                raise ValueError("truncated blend header")
            return chunk
        try:
            parse_header(read)
        except ValueError:
            return False
        return True
    if suffix in SIGNATURES:
        return data.startswith(SIGNATURES[suffix])
    if suffix in ('.wav', '.webp'):
        return data.startswith(b'RIFF') and data[8:12] == (b'WAVE' if suffix == '.wav' else b'WEBP')
    return suffix in ('.mp4', '.mov') and data[4:8] == b'ftyp'


def validate_open(path, expected, *, dir_fd=None):
    """Return the exact path after checking the scanned inode and document prefix."""
    # O_PATH pins without opening devices, FIFOs or symlink targets.
    name = Path(path).name if dir_fd is not None else path
    pinned = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    try:
        before = os.fstat(pinned)
        if not open_candidate(path, before.st_mode) or file_identity(before) != expected:
            raise ValueError('file changed or unsupported')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if file_identity(os.fstat(fd)) != expected:
                raise ValueError('file changed')
            suffix = Path(path).suffix.casefold()
            limit = 17 if suffix == ".blend" else PREFIX_LIMIT
            data = read_exact(fd, min(limit, before.st_size))
            if suffix == '.blend' and not data.startswith(b'BLENDER'):
                validate_compressed_blend(
                    lambda offset, count: read_exact(fd, count, offset=offset), before.st_size, data[:4])
            elif not supported_prefix(suffix, data, before.st_size > len(data)):
                raise ValueError('unsupported document prefix')
            if (file_identity(os.fstat(fd)) != expected
                    or file_identity(os.stat(name, dir_fd=dir_fd, follow_symlinks=False)) != expected):
                raise ValueError('file changed')
        finally:
            os.close(fd)
    finally:
        os.close(pinned)
    return path


def verify_open_dispatch(path, expected, validated_path):
    """Recheck the exact approved document immediately before URL dispatch."""
    if validated_path != path:
        raise ValueError('unexpected open target')
    info = os.lstat(path)
    if not open_candidate(path, info.st_mode) or file_identity(info) != expected:
        raise ValueError('file changed or unsupported')
    return path
