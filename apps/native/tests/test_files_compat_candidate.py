"""Metadata-only compatibility filtering preserves the existing path policy."""
import stat
import unittest
from pathlib import Path

from apps.native.files_compat import COMPAT_SUFFIXES, compat_candidate


class CompatCandidateTests(unittest.TestCase):
    def test_control_and_bidi_boundaries_match_original_policy(self):
        points = list(range(256)) + list(range(0x061a, 0x0620)) + list(range(0x200b, 0x2070))
        points += [0xac00, 0xd7a3, 0x1f600, 0x10ffff]
        for point in points:
            char = chr(point)
            unsafe = (point < 32 or 127 <= point <= 159
                      or char in '\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069')
            for path in (f'/tmp/a{char}b.exe', f'/tmp/a{char}b/setup.exe'):
                with self.subTest(point=point, path=path):
                    self.assertEqual(compat_candidate(path, stat.S_IFREG | 0o600), not unsafe)

    def test_suffix_mode_and_path_boundaries(self):
        paths = ['/tmp/한글.EXE', '/tmp/.hidden', '/tmp/a.', '/tmp/ordinary.blend',
                 '/tmp/a/b/noext', '/tmp/.hidden.py', '/tmp/' + 'a' * 4091,
                 '/tmp/' + 'a' * 4092]
        paths += ['/tmp/app' + suffix.upper() for suffix in sorted(COMPAT_SUFFIXES)]
        for path in paths:
            for mode in (stat.S_IFREG | 0o600, stat.S_IFREG | 0o700, stat.S_IFDIR, stat.S_IFLNK):
                suffix = Path(path).suffix.casefold()
                expected = (stat.S_ISREG(mode) and len(path) <= 4096
                            and (suffix in COMPAT_SUFFIXES or not suffix or bool(mode & 0o111)))
                with self.subTest(path=path[:100], mode=mode):
                    self.assertEqual(compat_candidate(path, mode), expected)
        for path in (None, 7, Path('/tmp/file.exe'), 'relative.exe', ''):
            self.assertFalse(compat_candidate(path, stat.S_IFREG | 0o700))

    def test_ordinary_paths_do_not_construct_path_objects(self):
        from unittest.mock import patch
        from apps.native import files_compat, files_preview
        with patch.object(files_compat, 'Path', side_effect=AssertionError('candidate allocated Path')), \
                patch.object(files_preview, 'Path', side_effect=AssertionError('suffix allocated Path')):
            for name, expected in [('app.EXE', True), ('noext', True), ('scene.blend', False),
                                   ('a..DLL', True), ('render.png', False), ('한글.JAR', True)]:
                self.assertEqual(compat_candidate('/tmp/' + name, stat.S_IFREG | 0o600), expected)

    def test_unusual_suffix_paths_preserve_pathlib_semantics(self):
        paths = ['/tmp/a.exe/', '/tmp/a.exe/.', '/tmp/a.exe//', '/tmp/a.exe/..',
                 '/tmp/.exe', '/tmp/..exe', '/tmp/a.exe.', '/tmp/.hidden.py',
                 '/tmp/a\\b.EXE', '//tmp/a.DLL', '/tmp/a.\udcff']
        for path in paths:
            for mode in (stat.S_IFREG | 0o600, stat.S_IFREG | 0o700, stat.S_IFDIR, stat.S_IFLNK):
                suffix = Path(path).suffix.casefold()
                expected = stat.S_ISREG(mode) and (suffix in COMPAT_SUFFIXES or not suffix or bool(mode & 0o111))
                self.assertEqual(compat_candidate(path, mode), expected, repr(path))
