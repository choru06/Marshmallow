"""Conservative, bounded document-open validation for the native file browser."""
import codecs
import os
import re
import stat
from pathlib import Path

from .files_preview import file_identity, folded_suffix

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


# Same control and directional formatting characters as the old per-character
# check. Run the compiled scan only for regular, non-executable documents.
BLOCKED_PATH = re.compile(r'[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]')


def open_candidate(path, mode):
    return (isinstance(path, str) and os.path.isabs(path)
            and stat.S_ISREG(mode) and not mode & 0o111
            and folded_suffix(path) in OPEN_SUFFIXES
            and BLOCKED_PATH.search(path) is None)


def supported_prefix(suffix, data, truncated):
    if suffix in TEXT_SUFFIXES:
        try:
            text = codecs.getincrementaldecoder('utf-8-sig')().decode(data, final=not truncated)
        except UnicodeError:
            return False
        if any(ord(c) < 32 and c not in '\t\r\n' or 127 <= ord(c) <= 159 for c in text):
            return False
        folded = text.lstrip().casefold()
        return (not folded.startswith(('#!', '<html', '<!doctype html', '<?xml', '<svg'))
                and '[desktop entry]' not in folded and '[desktop action' not in folded)
    if suffix in ZIP_SUFFIXES:
        return data.startswith(b'PK\x03\x04')
    if suffix in SIGNATURES:
        return data.startswith(SIGNATURES[suffix])
    if suffix in ('.wav', '.webp'):
        return data.startswith(b'RIFF') and data[8:12] == (b'WAVE' if suffix == '.wav' else b'WEBP')
    return suffix in ('.mp4', '.mov') and data[4:8] == b'ftyp'


def validate_open(path, expected):
    """Return the exact path after checking the scanned inode and document prefix."""
    # O_PATH pins without opening devices, FIFOs or symlink targets.
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(pinned)
        if not open_candidate(path, before.st_mode) or file_identity(before) != expected:
            raise ValueError('file changed or unsupported')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            if file_identity(os.fstat(fd)) != expected:
                raise ValueError('file changed')
            data = os.read(fd, PREFIX_LIMIT)
            if not supported_prefix(Path(path).suffix.casefold(), data, before.st_size > len(data)):
                raise ValueError('unsupported document prefix')
            if (file_identity(os.fstat(fd)) != expected
                    or file_identity(os.lstat(path)) != expected):
                raise ValueError('file changed')
        finally:
            os.close(fd)
    finally:
        os.close(pinned)
    return path
