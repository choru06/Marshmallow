import os
from pathlib import Path
from contextlib import redirect_stderr
from io import StringIO
from unittest.mock import patch
import subprocess
import sys
import tempfile
import unittest
from apps.native.app_catalog import APPS, CATALOG, DESKTOP_IDS, smoke_options
from apps.native.launcher import desktop_entry, manage_apps
from apps.native.native_package import REQUIRED, managed_entry
from apps.native.task_launcher import desktop_entry as task_entry
from apps.native.photos_launcher import desktop_entry as photo_entry


class CatalogTests(unittest.TestCase):
    def test_catalog_matches_runtime_files(self):
        root = Path(__file__).resolve().parents[3]
        self.assertEqual(len(APPS), 16)
        self.assertEqual(len(CATALOG), 17)
        self.assertEqual(len(DESKTOP_IDS), 16)
        for app in CATALOG.values():
            path = 'apps/native/qml/' + app.qml
            self.assertIn(path, REQUIRED)
            self.assertTrue((root / path).is_file(), path)
            self.assertEqual(bool(app.optional), bool(app.packages))
        self.assertNotIn(CATALOG['gallery'].desktop_id, DESKTOP_IDS)

    def test_existing_entries_are_byte_compatible(self):
        root, python = Path('/opt/mallow'), Path('/usr/bin/python3')
        self.assertEqual(desktop_entry('processes', root, python), task_entry(root, python))
        self.assertEqual(desktop_entry('photos', root, python), photo_entry(root, python))
        for app in APPS:
            raw = desktop_entry(app.id, root, python).decode()
            self.assertIn('-m apps.native ' + app.id, raw)
            self.assertIn('Name[ko]=마시멜로 ', raw)
            self.assertIn('Terminal=false\n', raw)
            self.assertNotIn('OnlyShowIn=', raw)
        with self.assertRaises(ValueError):
            desktop_entry('gallery', root, python)

    def test_all_entries_preserve_conflicting_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            qml = root / 'checkout/apps/native/qml'
            qml.mkdir(parents=True)
            for app in APPS:
                (qml / app.qml).touch()
            interpreter = root / 'python'
            interpreter.touch(mode=0o700)
            data = root / 'data'
            ids = [app.id for app in APPS]
            self.assertEqual(set(manage_apps(data, root/'checkout', interpreter, ids, 'status').values()), {'absent'})
            self.assertFalse(data.exists())
            self.assertEqual(set(manage_apps(data, root/'checkout', interpreter, ids, 'register').values()), {'registered'})
            files = list((data/'applications').glob('*.desktop'))
            self.assertEqual(len(files), 16)
            keep = data/'applications'/CATALOG['notes'].desktop_id
            keep.write_text('custom entry')
            self.assertEqual(manage_apps(data, root/'checkout', interpreter, ids, 'register')['notes'], 'conflict')
            results = manage_apps(data, root/'checkout', interpreter, ids, 'remove')
            self.assertEqual(results['notes'], 'conflict')
            self.assertEqual(set(v for k,v in results.items() if k != 'notes'), {'absent'})
            self.assertEqual(keep.read_text(), 'custom entry')
            self.assertEqual(list((data/'applications').glob('*.desktop')), [keep])

    def test_smoke_storage_is_disposable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            files = smoke_options('files', path)
            self.assertTrue(files['files_home'].is_dir())
            self.assertEqual(list(files['files_home'].iterdir()), [])
            self.assertEqual(files['favorites_path'], path/'private/favorites.json')
            for app in APPS:
                if app.store:
                    self.assertEqual(smoke_options(app.id, path), {app.store: path/'private/store.sqlite3'})
            self.assertEqual(smoke_options('calculator', path), {})

    def test_list_and_photo_smoke_guard_without_qt(self):
        root = Path(__file__).resolve().parents[3]
        argv = [sys.executable, '-B', '-m', 'apps.native']
        listing = subprocess.run([*argv, '--list-apps'], cwd=root, capture_output=True, text=True, timeout=10)
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertEqual([line.split()[0] for line in listing.stdout.splitlines()], [a.id for a in APPS])
        denied = subprocess.run([*argv, 'photos', '--check-runtime', '/tmp/file.png'], cwd=root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(denied.returncode, 2, denied.stderr)
        self.assertIn('사용자 파일', denied.stderr)

    def test_installer_entry_recognized_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root/'marshmallow-standalone/1.0'
            qml = bundle/'apps/native/qml'
            qml.mkdir(parents=True)
            (qml/'Processes.qml').touch()
            interpreter = root/'python'
            interpreter.touch(mode=0o700)
            data = root/'data'
            entry = data/'applications'/CATALOG['processes'].desktop_id
            entry.parent.mkdir(parents=True)
            raw = managed_entry(bundle)
            entry.write_bytes(raw)
            for action in ('status', 'register', 'remove'):
                self.assertEqual(manage_apps(data, bundle, interpreter, ['processes'], action),
                                 {'processes': 'managed'})
                self.assertEqual(entry.read_bytes(), raw)
            self.assertEqual(manage_apps(data, root/'other', interpreter, ['processes'], 'status'),
                             {'processes': 'conflict'})

    def test_photo_cli_option_order_and_guard(self):
        from apps.native.__main__ import _main_locked

        with patch('apps.native.__main__._run', return_value=0) as run:
            for argv in (['photos', '--dark', '/tmp/한글.png'],
                         ['--dark', 'photos', '/tmp/한글.png'],
                         ['photos', '/tmp/한글.png', '--dark']):
                with self.subTest(argv=argv):
                    self.assertEqual(_main_locked(argv), 0)
                    options = run.call_args.args[0]
                    self.assertEqual((options.app, options.photo_path, options.dark),
                                     ('photos', '/tmp/한글.png', True))
            self.assertEqual(_main_locked(['photos', '--', '-file.png']), 0)
            self.assertEqual(run.call_args.args[0].photo_path, '-file.png')
            run.reset_mock()
            for argv, message in (
                (['photos', '--check-runtime', '/tmp/a.png'], '사용자 파일'),
                (['photos', '/tmp/a.png', '--check-runtime'], '사용자 파일'),
                (['notes', '--dark', '/tmp/a.png'], '사진 앱 전용'),
            ):
                with self.subTest(argv=argv), redirect_stderr(StringIO()) as err:
                    with self.assertRaises(SystemExit) as caught:
                        _main_locked(argv)
                    self.assertEqual(caught.exception.code, 2)
                    self.assertIn(message, err.getvalue())
            run.assert_not_called()
