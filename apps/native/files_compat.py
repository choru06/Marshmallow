# SPDX-License-Identifier: MIT
"""Read-only compatibility hints for one explicitly selected file."""
import os
from pathlib import Path
import shutil
import stat

from apps.compat.core import FILE_RUNTIME_ARGS, SUFFIXES, routes
from .files_preview import file_identity

COMPAT_SUFFIXES = frozenset(SUFFIXES) | frozenset(
    suffix for suffixes, _ in FILE_RUNTIME_ARGS.values() for suffix in suffixes
)


def compat_candidate(path, mode):
    if (not isinstance(path, str) or not os.path.isabs(path)
            or not stat.S_ISREG(mode) or len(path) > 4096
            or any(ord(c) < 32 or 127 <= ord(c) <= 159
                   or c in '\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069'
                   for c in path)):
        return False
    suffix = Path(path).suffix.casefold()
    # Metadata only during scanning. Extensionless/executable files may be ELF.
    return suffix in COMPAT_SUFFIXES or not suffix or bool(mode & 0o111)


def inspect_compat(path, expected, lookup=shutil.which):
    """Recheck the scanned file before and after bounded header inspection.

    A read-only hint, not race-free trust validation or execution approval.
    """
    before = os.lstat(path)
    if not compat_candidate(path, before.st_mode) or file_identity(before) != expected:
        raise ValueError("file changed or unsupported")
    if str(Path(path).resolve(strict=True)) != path:
        raise ValueError("file path changed")
    result = routes(path, lookup=lookup)
    after = os.lstat(path)
    if (not compat_candidate(path, after.st_mode) or file_identity(after) != expected
            or str(Path(path).resolve(strict=True)) != path):
        raise ValueError("file changed during inspection")
    return result
