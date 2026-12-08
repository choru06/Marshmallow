#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Strict App Lab request/state and final file observation boundaries."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.lab import cli, file_io
from apps.lab.storage import LabError, Store, atomic_write, json_bytes


class LabJsonBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store({'HOME': temp.name})
        self.state = {'version': 1, 'icons': {}, 'profiles': {}}
        self.store.write(self.state)

    def test_invalid_request_never_reaches_manager(self):
        for request in ('{"op":"reset-icon","op":"overrides"}',
                        '{"op":"overrides","x":{"a":1,"a":2}}',
                        '{"op":"overrides","x":NaN}',
                        '{"op":"overrides","x":Infinity}',
                        '{"op":"overrides","x":-Infinity}',
                        '{"op":"overrides","x":1e999}',
                        r'{"op":"overrides","x":"\ud800"}',
                        r'{"op":"overrides","\udfff":1}'):
            with self.subTest(request=request), patch.object(cli, 'Manager') as manager:
                manager.return_value.dispatch.return_value = {'ok': True}
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(cli.main(['--request', request]), 1)
                self.assertEqual(json.loads(output.getvalue())['code'], 'invalid-json')
                manager.assert_not_called()

    def test_bad_saved_state_remains_untouched(self):
        for extra in ('NaN', 'Infinity', '-Infinity', '1e999',
                      r'"\ud800"', r'{"\udfff":1}', '{"a":1,"a":2}'):
            with self.subTest(extra=extra):
                raw = ('{"version":1,"icons":{},"profiles":{},"extra":' + extra + '}').encode()
                atomic_write(self.store.path, raw)
                with self.assertRaises(LabError) as error:
                    self.store.read()
                self.assertEqual(error.exception.code, 'state-invalid')
                self.assertEqual(self.store.path.read_bytes(), raw)

    def test_bad_values_cannot_overwrite_valid_state(self):
        before = self.store.path.read_bytes()
        for bad in (float('nan'), float('inf'), float('-inf'), '\ud800'):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(ValueError):
                    self.store.write(dict(self.state, extra=bad))
                self.assertEqual(self.store.path.read_bytes(), before)
                with self.assertRaises(ValueError):
                    json_bytes({'extra': bad})

    def test_valid_unicode_and_finite_float_round_trip(self):
        valid = dict(self.state, extra={'한글😀': ['\U0001f600', 1.5, -2.5e-30, r'\ud800']})
        self.store.write(valid)
        self.assertEqual(self.store.read(), valid)
        request = r'{"op":"overrides","x":"\ud83d\ude00","n":1.5}'
        with patch.object(cli, 'Manager') as manager, contextlib.redirect_stdout(io.StringIO()):
            manager.return_value.dispatch.return_value = {'ok': True}
            self.assertEqual(cli.main(['--request', request]), 0)
            manager.return_value.dispatch.assert_called_once_with({'op': 'overrides', 'x': '😀', 'n': 1.5})

    def test_late_same_inode_edit_is_rejected(self):
        path = self.root / 'source.json'
        for change in ('content', 'size', 'mode'):
            with self.subTest(change=change):
                path.write_bytes(b'original')
                path.chmod(0o600)
                os.utime(path, ns=(1000000000, 1000000000))
                original = os.stat
                def final_stat(*args, **kwargs):
                    if change == 'content':
                        path.write_bytes(b'replaced')
                    elif change == 'size':
                        path.write_bytes(b'x' * 65)
                    else:
                        path.chmod(0o644)
                    return original(*args, **kwargs)
                with patch.object(file_io.os, 'stat', side_effect=final_stat), self.assertRaises(ValueError):
                    file_io.read_regular(path, 64)

    def test_stable_file_and_allowed_link_still_read(self):
        path = self.root / 'source.json'
        path.write_bytes(b'original')
        link = self.root / 'link.json'
        link.symlink_to(path)
        self.assertEqual(file_io.read_regular(path, 8), b'original')
        self.assertEqual(file_io.read_regular(link, 8, follow_symlinks=True), b'original')
        with self.assertRaises(OSError):
            file_io.read_regular(link, 8)


if __name__ == '__main__':
    unittest.main()
