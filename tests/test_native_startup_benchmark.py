"""Native startup comparison contracts without a Qt dependency."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import benchmark_native_startup as bench


class NativeStartupTests(unittest.TestCase):
    def report(self, value=10, name='files', qt='6.12.1'):
        return {'app': name, 'qt': qt, 'python': '3.12.3', 'rootMs': value,
                'readyMs': value * 2, 'failures': []}

    def test_first_process_rows_are_recorded_once_before_final_sample(self):
        report = {'rootMs': None, 'firstRowsMs': None}
        host = SimpleNamespace(rows=[{'pid': 1}], failed=False, busy=True)
        bench.observe_first_rows(report, host, lambda: 10)
        self.assertIsNone(report['firstRowsMs'])
        report['rootMs'] = 20
        host.rows = []
        bench.observe_first_rows(report, host, lambda: 30)
        self.assertIsNone(report['firstRowsMs'])
        host.rows = [{'pid': 1}]
        host.failed = True
        bench.observe_first_rows(report, host, lambda: 40)
        self.assertIsNone(report['firstRowsMs'])
        host.failed = False
        bench.observe_first_rows(report, host, lambda: 50)
        self.assertEqual(report['firstRowsMs'], 50)
        host.busy = False
        bench.observe_first_rows(report, host, lambda: 100)
        self.assertEqual(report['firstRowsMs'], 50)

    def test_process_comparison_checks_first_rows_order_and_speedup(self):
        old = dict(self.report(100, 'processes'), firstRowsMs=200)
        new = dict(self.report(50, 'processes'), firstRowsMs=60)
        reports = {'baseline': {'processes': [old] * 2},
                   'candidate': {'processes': [new] * 2}}
        metrics = bench.compare(reports, ['processes'], 2)
        self.assertEqual(metrics['processes.firstRowsMs']['p95Speedup'], 200 / 60)
        for invalid in (None, 49, 101, True, float('inf')):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                bench.valid_report(dict(new, firstRowsMs=invalid), 'processes')
        with self.assertRaises(ValueError):
            bench.valid_report(self.report(50, 'processes'), 'processes')
        with self.assertRaises(ValueError):
            bench.valid_report(dict(self.report(), firstRowsMs=10), 'files')

    def test_launch_passes_parent_clock_after_fixture_setup(self):
        report = self.report()
        with patch.object(bench.time, 'monotonic_ns', return_value=123456789), \
                patch.object(bench.subprocess, 'run', return_value=SimpleNamespace(
                    returncode=0, stdout=bench.PREFIX + json.dumps(report), stderr='')) as run:
            self.assertEqual(bench.launch(Path('/checkout'), 'files'), report)
        command = run.call_args.args[0]
        self.assertEqual(command[-4:], ['--worker', '/checkout', 'files', '123456789'])
        self.assertEqual(run.call_args.kwargs['env']['QT_QPA_PLATFORM'], 'offscreen')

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
