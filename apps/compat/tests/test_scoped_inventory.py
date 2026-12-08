# SPDX-License-Identifier: MIT
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from apps.compat.core import CompatError
from apps.compat.scoped_inventory import discover_scopes, diagnose_scope, register_scoped


class ScopedInventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.binary = Path(tmp.name) / 'engine'
        self.binary.write_text('fixture')
        self.binary.chmod(0o700)
        self.calls = []
        self.bottles = {'Work': {'Name': 'Work', 'Runner': 'wine', 'Secret': 'private-path'}}
        self.programs = [{'name': 'Editor', 'path': 'C:/Editor.exe', 'arguments': 'private-token'}]
        self.boxes = 'ID | NAME | STATUS | IMAGE\n123456789abc | dev | Up 2 hours | ubuntu:24.04\n'
        self.addCleanup(patch.stopall)
        patch('os.geteuid', return_value=1000).start()

    def runner(self, argv):
        self.calls.append(argv)
        if argv[-2:] == ('list', 'bottles'):
            return 'ok', json.dumps(self.bottles)
        if argv[-3:] == ('programs', '-b', 'Work'):
            return 'ok', json.dumps(self.programs)
        if argv[-2:] == ('list', '--no-color'):
            return 'ok', self.boxes
        self.fail(f'unexpected command {argv}')

    def query(self, engine, scope=None, **kw):
        return discover_scopes(engine, scope, lookup=lambda _: str(self.binary), runner=self.runner, **kw)

    def test_list_and_selected_programs_privacy(self):
        result = self.query('bottles')
        self.assertEqual(result['status'], 'snapshot')
        self.assertEqual(result['apps'], [])
        self.assertEqual(result['environments'][0]['name'], 'Work')
        self.assertEqual(len(self.calls), 1)
        selected = self.query('bottles', 'Work')
        self.assertEqual(selected['apps'][0]['target'], 'Work/Editor')
        raw = json.dumps(selected)
        for value in ('private-path', 'private-token', 'C:/Editor.exe'):
            self.assertNotIn(value, raw)
        self.assertEqual(len(self.calls), 4)

    def test_flatpak_exact_existing_adapter(self):
        self.query('bottles-flatpak', 'Work')
        self.assertTrue(all(argv[1:5] == ('run', '--command=bottles-cli', 'com.usebottles.bottles', '--json') for argv in self.calls))

    def test_duplicate_and_invalid_programs(self):
        self.programs += [{'name': 'Editor', 'path': 'C:/other.exe'}, {'name': 'Good', 'path': 'C:/good.exe'},
                          {'name': '-bad', 'path': 'x'}, {'name': 'Removed', 'removed': True, 'path': 'x'}]
        result = self.query('bottles', 'Work')
        self.assertEqual(result['status'], 'partial')
        self.assertEqual([r['target'] for r in result['apps']], ['Work/Good'])

    def test_duplicate_json_and_unknown_scope(self):
        with patch.object(self, 'runner', return_value=('ok', '{"Work":{},"Work":{}}')):
            self.assertEqual(self.query('bottles')['status'], 'invalid-output')
        self.assertEqual(self.query('bottles', 'Missing')['status'], 'scope-not-reported')
        self.assertEqual(len(self.calls), 1)

    def test_distrobox_list_without_enter(self):
        result = self.query('distrobox', 'dev')
        self.assertEqual(result['environments'][0]['state'], 'running')
        self.assertEqual(result['apps'], [])
        self.assertEqual(self.calls, [(str(self.binary), 'list', '--no-color')])
        self.assertEqual(diagnose_scope('distrobox', 'dev/editor', query=self.query)['status'], 'scope-reported-command-unchecked')

    def test_paused_and_unknown_container_state(self):
        for raw, expected in [('Up 2 hours (Paused)', 'paused'), ('Paused', 'paused'),
                              ('Exited (0) 3 hours ago', 'stopped'), ('Restarting', 'unknown')]:
            with self.subTest(raw=raw):
                self.boxes = 'ID | NAME | STATUS | IMAGE\n123456789abc | dev | ' + raw + ' | ubuntu:24.04\n'
                self.assertEqual(self.query('distrobox')['environments'][0]['state'], expected)

    def test_distrobox_duplicate_and_malformed(self):
        self.boxes += '23456789abcd | dev | Exited | ubuntu:24.04\ninvalid | phantom | Up | x\n'
        result = self.query('distrobox')
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['environments'], [])

    def test_registration_requeries_and_rejects_changed_program(self):
        store = Mock()
        snapshot = self.query('bottles', 'Work')
        register_scoped(store, snapshot, 'Work/Editor', query=self.query)
        store.add.assert_called_once_with('Editor (Work)', 'bottles', 'Work/Editor', reuse_existing=True)
        store.reset_mock()
        self.programs[0]['path'] = 'C:/different.exe'
        with self.assertRaises(CompatError):
            register_scoped(store, snapshot, 'Work/Editor', query=self.query)
        store.add.assert_not_called()

    def test_distrobox_explicit_command_and_replaced_container(self):
        store = Mock()
        snapshot = self.query('distrobox', 'dev')
        register_scoped(store, snapshot, 'dev/editor', query=self.query)
        store.add.assert_called_once_with('editor (dev)', 'distrobox', 'dev/editor', reuse_existing=True)
        store.reset_mock()
        self.boxes = self.boxes.replace('123456789abc', '999999999999')
        with self.assertRaises(CompatError):
            register_scoped(store, snapshot, 'dev/editor', query=self.query)
        store.add.assert_not_called()

    def test_missing_and_partial_not_absence(self):
        self.programs = []
        self.assertEqual(diagnose_scope('bottles', 'Work/Editor', query=self.query)['status'], 'not-in-reported-programs')
        self.programs = [{'name': '-bad', 'path': 'x'}]
        self.assertEqual(diagnose_scope('bottles', 'Work/Editor', query=self.query)['status'], 'unknown')
        self.assertEqual(discover_scopes('bottles', lookup=lambda _: None)['status'], 'command-missing')

    def test_changed_scope_and_tool_discard_results(self):
        original = self.runner
        def changed(argv):
            result = original(argv)
            if 'programs' in argv:
                self.bottles['Work']['Runner'] = 'other'
            return result
        with patch.object(self, 'runner', side_effect=changed):
            self.assertEqual(self.query('bottles', 'Work')['status'], 'scope-changed')
        def changed_tool(argv):
            result = original(argv)
            before = self.binary.stat()
            self.binary.write_text('changed')
            # A same-size write may share a timestamp tick with fixture setup.
            os.utime(self.binary, ns=(before.st_atime_ns, before.st_mtime_ns - 1_000_000_000))
            return result
        with patch.object(self, 'runner', side_effect=changed_tool):
            self.assertEqual(self.query('bottles')['status'], 'command-changed')

    def test_real_child_registry_and_exact_launch_plan(self):
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        binary = self.binary
        binary.write_text("#!/usr/bin/python3\nimport json,sys\na=sys.argv[1:]\n"
                          "if a==['--json','list','bottles']: print(json.dumps({'Work':{'Name':'Work'}}))\n"
                          "elif a==['--json','programs','-b','Work']: print(json.dumps([{'name':'Editor','path':'C:/Editor.exe'}]))\n"
                          "else: raise SystemExit(93)\n")
        query = lambda e, s=None: discover_scopes(e, s, lookup=lambda _: str(binary))
        store = Catalog(binary.parent / 'catalog', planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(binary)))
        snapshot = query('bottles', 'Work')
        self.assertEqual(snapshot['status'], 'snapshot')
        self.assertEqual(store.list()['apps'], [])
        first = register_scoped(store, snapshot, 'Work/Editor', query=query)
        second = register_scoped(store, snapshot, 'Work/Editor', query=query)
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(store.plan(first['id']).argv, (str(binary), 'run', '-b', 'Work', '-p', 'Editor'))
        self.assertEqual(len(store.list()['apps']), 1)

    def test_real_flatpak_and_distrobox_read_only_argv(self):
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        binary = self.binary
        binary.write_text("#!/usr/bin/python3\nimport json,sys\na=sys.argv[1:]\n"
                          "if a[:3]==['run','--command=bottles-cli','com.usebottles.bottles']: a=a[3:]\n"
                          "if a==['--json','list','bottles']: print(json.dumps({'Work':{'Name':'Work'}}))\n"
                          "elif a==['--json','programs','-b','Work']: print(json.dumps([{'name':'Editor','path':'C:/Editor.exe'}]))\n"
                          "elif a==['list','--no-color']: print('ID | NAME | STATUS | IMAGE\\n123456789abc | dev | Exited | ubuntu:24.04')\n"
                          "else: raise SystemExit(93)\n")
        query = lambda e, s=None: discover_scopes(e, s, lookup=lambda _: str(binary))
        store = Catalog(binary.parent / 'catalog', planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(binary)))
        for engine, scope, target, argv in (
                ('bottles-flatpak', 'Work', 'Work/Editor', ('run', '--command=bottles-cli', 'com.usebottles.bottles', 'run', '-b', 'Work', '-p', 'Editor')),
                ('distrobox', 'dev', 'dev/editor', ('enter', '--name', 'dev', '--no-tty', '--', 'editor'))):
            with self.subTest(engine=engine):
                snapshot = query(engine, scope)
                self.assertEqual(snapshot['status'], 'snapshot')
                app = register_scoped(store, snapshot, target, query=query)
                self.assertEqual(store.plan(app['id']).argv, (str(binary),) + argv)
        self.assertEqual(len(store.list()['apps']), 2)

    def test_root_and_invalid_never_query(self):
        with patch('os.geteuid', return_value=0):
            self.assertEqual(self.query('distrobox')['status'], 'root-refused')
        for engine, scope in [('unknown', None), ('bottles', '-bad'), ('distrobox', 'a/b')]:
            with self.assertRaises(CompatError):
                self.query(engine, scope)
        self.assertEqual(self.calls, [])

    def test_expired_snapshot_discarded(self):
        with patch('apps.compat.scoped_inventory._query_clock', side_effect=[0., 0., 9., 9.]):
            self.assertEqual(self.query('distrobox')['status'], 'timeout')


if __name__ == '__main__':
    unittest.main()
