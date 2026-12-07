"""Native startup comparison contracts without a Qt dependency."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import benchmark_native_startup as bench


class NativeStartupTests(unittest.TestCase):
    def report(self, value=10, name='files', qt='6.12.1'):
        return {'app': name, 'qt': qt, 'python': '3.12.3', 'rootMs': value,
                'readyMs': value * 2, 'failures': []}

    def test_profile_is_fresh_and_isolated(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
                'HOME': '/real', 'XDG_DATA_HOME': '/real/data',
                'QT_QPA_PLATFORM': 'wayland', 'DBUS_SESSION_BUS_ADDRESS': 'real',
                'MARSHMALLOW_STANDALONE': '1'}):
            root = Path(tmp)
            env = bench.isolated_env(root, 'files')
            self.assertEqual(env['HOME'], str(root / 'home'))
            self.assertEqual(env['XDG_DATA_HOME'], str(root / 'data'))
            self.assertEqual(env['QT_QPA_PLATFORM'], 'offscreen')
            self.assertEqual(env['QT_QUICK_BACKEND'], 'software')
            self.assertEqual(env['QML_DISABLE_DISK_CACHE'], '1')
            self.assertNotIn('DBUS_SESSION_BUS_ADDRESS', env)
            self.assertNotIn('MARSHMALLOW_STANDALONE', env)
            self.assertEqual(len(list((root / 'home').iterdir())), bench.FILE_COUNT)
            self.assertEqual((root / 'runtime').stat().st_mode & 0o777, 0o700)
            self.assertEqual(json.loads((root / 'config/marshmallow-touch.json').read_text())['schemaVersion'], 5)

    def test_rejects_invalid_or_incomplete_report(self):
        for field, value in [('app', 'notes'), ('rootMs', 0), ('readyMs', 1),
                             ('rootMs', True), ('rootMs', float('nan')), ('rootMs', 10**400),
                             ('qt', ''), ('failures', ['warning']), ('extra', float('nan'))]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                bench.valid_report(dict(self.report(), **{field: value}), 'files')

    def test_p50_p95_and_both_endpoints(self):
        reports = {'baseline': {'files': [self.report(100), self.report(200)]},
                   'candidate': {'files': [self.report(50), self.report(100)]}}
        metrics = bench.compare(reports, ['files'], 2)
        self.assertEqual(set(metrics), {'files.rootMs', 'files.readyMs'})
        self.assertEqual(metrics['files.rootMs']['baseline']['p50'], 100)
        self.assertEqual(metrics['files.rootMs']['baseline']['p95'], 200)
        self.assertEqual(metrics['files.readyMs']['p95Speedup'], 2)
        reports['candidate']['files'][1]['qt'] = 'different'
        with self.assertRaises(ValueError):
            bench.compare(reports, ['files'], 2)
        reports['candidate']['files'].pop()
        with self.assertRaises(ValueError):
            bench.compare(reports, ['files'], 2)

    def test_cli_alternates_revisions_and_refuses_incomplete_run(self):
        args = ['--baseline', '/baseline', '--candidate', '/candidate', '--apps', 'files', '--runs', '2']
        order = []
        def launch(root, name):
            order.append(root.name)
            return self.report(20 if root.name == 'baseline' else 10, name)
        with patch.object(bench, 'revision', side_effect=lambda root: root.name), \
                patch.object(bench, 'launch', side_effect=launch), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(bench.main(args), 0)
        self.assertEqual(order, ['baseline', 'candidate', 'candidate', 'baseline'])
        self.assertTrue(json.loads(out.getvalue().split(' ', 1)[1])['complete'])
        with patch.object(bench, 'revision', side_effect=lambda root: root.name), \
                patch.object(bench, 'launch', side_effect=ValueError('missing Qt')), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(bench.main(args), 1)
        result = json.loads(out.getvalue().split(' ', 1)[1])
        self.assertFalse(result['complete'])
        self.assertNotIn('metrics', result)

    def test_target_fails_without_claiming_incomplete_measurement(self):
        args = ['--baseline', '/baseline', '--candidate', '/candidate', '--apps', 'files',
                '--runs', '2', '--target-speedup', '100']
        for candidate, expected in ((1, 0), (2, 2)):
            with patch.object(bench, 'revision', side_effect=lambda root: root.name), \
                    patch.object(bench, 'launch', side_effect=lambda root, name:
                                 self.report(100 if root.name == 'baseline' else candidate, name)), \
                    contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(bench.main(args), expected)
            result = json.loads(out.getvalue().split(' ', 1)[1])
            self.assertTrue(result['complete'])
            self.assertEqual(result['goal']['met'], expected == 0)


if __name__ == '__main__':
    unittest.main()
