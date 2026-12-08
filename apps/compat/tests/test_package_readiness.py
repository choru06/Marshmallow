# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from apps.compat.core import CompatError
from apps.compat.package_readiness import readiness, wayland_hint

RUNNING = 'Session: RUNNING\nContainer: RUNNING\nIP address: private\n'
STOPPED = 'Session: STOPPED\nContainer: RUNNING\n'
APP = 'app/org.example.App/x86_64/stable'
RUNTIME = 'runtime/org.example.Platform/x86_64/24'
ANDROID = 'Name: App\npackageName: com.example.app\ncategories:\n\tandroid.intent.category.LAUNCHER\n'


class PackageReadinessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.binary = self.root / 'engine'
        self.binary.write_text('fixture')
        self.binary.chmod(0o700)
        self.calls = []
        patcher = patch('os.geteuid', return_value=1000)
        patcher.start()
        self.addCleanup(patcher.stop)

    def query(self, engine, target=None, responses=None, **kw):
        def run(argv):
            args = argv[1:]
            self.calls.append(args)
            if args not in responses:
                self.fail('unexpected command: ' + repr(args))
            value = responses[args]
            return value() if callable(value) else value
        return readiness(engine, target, lookup=lambda _: str(self.binary), runner=run, environ={}, **kw)

    def test_android_only_observes_running_session(self):
        rows = {('status',): ('ok', STOPPED)}
        result = self.query('android', 'com.example.app', rows)
        self.assertEqual(result['status'], 'unknown')
        self.assertEqual(result['observation'], 'session-not-confirmed-running')
        self.assertEqual(self.calls, [('status',)])
        self.assertNotIn('private', str(result))

    def test_android_reported_and_not_reported(self):
        rows = {('status',): ('ok', RUNNING), ('app', 'list'): ('ok', ANDROID)}
        self.assertEqual(self.query('android', 'com.example.app', rows)['status'], 'reported-app')
        self.assertEqual(self.calls, [('status',), ('app', 'list'), ('status',)])
        self.assertEqual(self.query('android', 'com.other.app', rows)['status'], 'not-in-reported-apps')
        for raw in ('', ANDROID + 'malformed\n'):
            rows[('app', 'list')] = ('ok', raw)
            self.assertEqual(self.query('android', 'com.other.app', rows)['status'], 'unknown')

    def test_android_state_change_discards_evidence(self):
        states = iter([RUNNING, STOPPED])
        rows = {('status',): lambda: ('ok', next(states)), ('app', 'list'): ('ok', ANDROID)}
        result = self.query('android', 'com.example.app', rows)
        self.assertEqual(result['status'], 'unknown')
        self.assertEqual(result['observation'], 'session-changed-or-unknown')

    def test_wayland_socket_metadata_and_session_hint(self):
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.root / 'wayland-0'))
        env = {'XDG_RUNTIME_DIR': str(self.root)}
        self.assertEqual(wayland_hint(env), 'socket-observed')
        self.assertEqual(wayland_hint({'WAYLAND_SOCKET': '5'}), 'inherited-fd-unchecked')
        self.assertEqual(wayland_hint(dict(env, WAYLAND_DISPLAY='../other')), 'invalid-environment')
        result = readiness('waydroid', lookup=lambda _: str(self.binary), runner=lambda _: ('ok', STOPPED), environ=env)
        self.assertEqual(result['session_start_hint'], 'waydroid session start')
        self.assertNotIn(str(self.root), str(result))
        result = readiness('waydroid', lookup=lambda _: str(self.binary), runner=lambda _: ('ok', RUNNING), environ=env)
        self.assertIsNone(result['session_start_hint'])

    def test_apk_metadata_hints_and_bad_archive(self):
        path = self.root / 'app.apk'
        path.write_bytes(b'not a ZIP')
        with self.assertRaises(CompatError):
            self.query('apk', str(path), {})
        self.assertEqual(self.calls, [])
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('AndroidManifest.xml', b'fixture only')
            z.writestr('lib/arm64-v8a/lib.so', b'fixture')
        with patch('apps.compat.inspect.platform.machine', return_value='x86_64'):
            report = self.query('apk', str(path), {('status',): ('ok', RUNNING)})
        self.assertEqual(report['apk']['native_abis'], ['arm64-v8a'])
        self.assertEqual(report['apk']['abi_hint'], 'no-exact-host-abi-reported')
        self.assertEqual(report['status'], 'reported-running')
        self.assertEqual(self.calls, [('status',)])

    def test_apk_mutation_invalidates_snapshot(self):
        path = self.root / 'app.apk'
        with zipfile.ZipFile(path, 'w') as z:
            z.writestr('AndroidManifest.xml', 'fixture')
        def mutate():
            path.write_bytes(b'changed')
            return 'ok', RUNNING
        with self.assertRaises(CompatError):
            self.query('apk', str(path), {('status',): mutate})

    def flat_responses(self, user=APP, system=''):
        return {('list', '--app', '--user', '--columns=ref:full'): ('ok', user),
                ('list', '--app', '--system', '--columns=ref:full'): ('ok', system),
                ('info', '--user', '--show-runtime', APP): ('ok', RUNTIME[8:]+'\n'),
                ('list', '--runtime', '--user', '--columns=ref:full'): ('ok', RUNTIME+'\n')}

    def test_flatpak_unique_ref_and_runtime(self):
        result = self.query('flatpak', 'org.example.App', self.flat_responses())
        self.assertEqual(result['status'], 'single-reported-ref')
        self.assertEqual(result['suggested_route'], {'engine': 'flatpak-user', 'target': APP})
        self.assertEqual(result['runtime']['ref'], RUNTIME)
        self.assertEqual(result['runtime']['status'], 'reported-in-selected-scope')
        self.assertEqual(len(self.calls), 4)

    def test_flatpak_ambiguous_or_incomplete_no_silent_choice(self):
        result = self.query('flatpak', 'org.example.App', self.flat_responses(system=APP))
        self.assertEqual(result['status'], 'multiple-reported-refs')
        self.assertIsNone(result['suggested_route'])
        self.assertEqual(len(result['matches']), 2)
        self.assertEqual(len(self.calls), 2)
        rows = self.flat_responses()
        rows[('list', '--app', '--system', '--columns=ref:full')] = ('timeout', '')
        result = self.query('flatpak', 'org.example.App', rows)
        self.assertEqual(result['status'], 'incomplete-scope-observation')
        self.assertIsNone(result['suggested_route'])
        self.assertEqual(result['matches'], [{'engine': 'flatpak-user', 'target': APP}])

    def test_exact_scope_and_runtime_failure(self):
        rows = self.flat_responses(system=APP)
        rows[('list', '--runtime', '--user', '--columns=ref:full')] = ('query-failed', '')
        result = self.query('flatpak-user', APP, rows)
        self.assertEqual(result['status'], 'reported-ref')
        self.assertEqual(result['runtime']['status'], 'unknown')
        self.assertEqual(result['runtime']['observation'], 'query-failed')
        rows[('list', '--app', '--user', '--columns=ref:full')] = ('ok', '')
        result = self.query('flatpak-user', APP, rows)
        self.assertEqual(result['status'], 'not-in-reported-refs')
        self.assertEqual(result['matches'], [])
        self.assertIsNone(result['suggested_route'])

    def test_exact_scope_skips_unselected_installation_and_worker(self):
        for scope in ('user', 'system'):
            with self.subTest(scope=scope):
                self.calls.clear()
                selected = ('list', '--app', '--' + scope, '--columns=ref:full')
                info = ('info', '--' + scope, '--show-runtime', APP)
                runtimes = ('list', '--runtime', '--' + scope, '--columns=ref:full')
                responses = {selected: ('ok', APP), info: ('ok', RUNTIME), runtimes: ('ok', RUNTIME)}
                with patch('apps.compat.inventory.ThreadPoolExecutor', side_effect=AssertionError('extra worker')):
                    result = self.query('flatpak-' + scope, APP, responses)
                self.assertEqual(result['status'], 'reported-ref')
                self.assertEqual(list(result['sources']), [scope])
                self.assertEqual(result['runtime']['status'], 'reported-in-selected-scope')
                self.assertEqual(self.calls, [selected, info, runtimes])

    def test_exact_scope_absence_or_failure_never_queries_other_scope(self):
        selected = ('list', '--app', '--system', '--columns=ref:full')
        for status, expected in (('ok', 'not-in-reported-refs'), ('timeout', 'incomplete-scope-observation')):
            self.calls.clear()
            result = self.query('flatpak-system', APP, {selected: (status, '')})
            self.assertEqual(result['status'], expected)
            self.assertEqual(self.calls, [selected])
            self.assertEqual(list(result['sources']), ['system'])

    def test_runtime_malformed_never_implies_absence(self):
        rows = self.flat_responses()
        rows[('info', '--user', '--show-runtime', APP)] = ('ok', '--bad\n')
        self.assertEqual(self.query('flatpak-user', APP, rows)['runtime']['observation'], 'invalid-runtime-ref')
        rows = self.flat_responses()
        rows[('list', '--runtime', '--user', '--columns=ref:full')] = ('ok', 'invalid\n')
        self.assertEqual(self.query('flatpak-user', APP, rows)['runtime']['status'], 'unknown')

    def test_binary_change_root_and_invalid_selectors(self):
        def changed():
            before = self.binary.stat()
            self.binary.write_text('changed')
            # The replacement has the same size. Ensure the change is observable
            # even when the filesystem records both writes in one clock tick.
            os.utime(self.binary, ns=(before.st_atime_ns, before.st_mtime_ns - 1_000_000_000))
            return 'ok', RUNNING
        self.assertEqual(self.query('waydroid', responses={('status',): changed})['status'], 'command-changed')
        with patch('os.geteuid', return_value=0):
            self.assertEqual(self.query('waydroid', responses={})['status'], 'root-refused')
        self.assertEqual(readiness('waydroid', lookup=lambda _: None)['status'], 'command-missing')
        for engine, target in (('android', '--bad'), ('flatpak-user', 'org.example.App'), ('flatpak', '--bad'), ('wine', 'x')):
            with self.assertRaises(CompatError):
                self.query(engine, target, {})

    def test_shared_deadline_discards_late_query(self):
        # Simulate suspend after a legitimate result and before it is published.
        times = iter([0, 0, 9, 9, 9])
        with patch('apps.compat.package_readiness._query_clock', side_effect=lambda: next(times, 9)):
            result = self.query('waydroid', responses={('status',): ('ok', RUNNING)})
        self.assertEqual(result['status'], 'timeout')


if __name__ == '__main__':
    unittest.main()
