"""Fast desktop launch must preserve the full CLI's options and checks."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

from apps.native import __main__ as launch
from apps.native.app_catalog import App, CATALOG


class NativeLaunchFastPathTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for app in CATALOG.values():
            for filename in app.files:
                path = self.root / 'apps/native' / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()

    def launch_options(self, args, **kwargs):
        with patch.object(launch, '_run', return_value=71) as run:
            self.assertEqual(launch._main_locked(args, self.root, **kwargs), 71)
            return vars(run.call_args.args[0]), run.call_args.kwargs

    def test_all_catalog_ids_match_full_parser_defaults(self):
        for app in CATALOG:
            with self.subTest(app=app):
                self.assertEqual(self.launch_options([app]), self.launch_options(['--', app]))

    def test_only_selected_payload_is_checked_for_plain_launch(self):
        calls = []
        original = App.is_available
        def checked(app, root):
            calls.append(app.id)
            return original(app, root)
        with patch.object(App, 'is_available', checked):
            self.launch_options(['files'])
        self.assertEqual(calls, ['files'])

    def test_pending_incomplete_and_symlink_payloads_fail_closed(self):
        for app in ('clipboard', 'disk'):
            with self.subTest(app=app):
                path = self.root / 'apps/native' / CATALOG[app].companion_files[0]
                path.unlink()
                with redirect_stderr(StringIO()), patch.object(launch, '_run') as run:
                    with self.assertRaises(SystemExit) as error:
                        launch._main_locked([app], self.root)
                    self.assertEqual(error.exception.code, 2)
                    run.assert_not_called()
                path.symlink_to(self.root / 'apps/native' / CATALOG[app].files[0])
                with redirect_stderr(StringIO()), patch.object(launch, '_run') as run:
                    with self.assertRaises(SystemExit) as error:
                        launch._main_locked([app], self.root)
                    self.assertEqual(error.exception.code, 2)
                    run.assert_not_called()

    def test_sys_argv_and_explicit_options(self):
        with patch.object(sys, 'argv', ['native', 'files']):
            self.assertEqual(self.launch_options(None), self.launch_options(['--', 'files']))
        options, _ = self.launch_options(['--dark', 'files', '--radius', '12'])
        self.assertTrue(options['dark'])
        self.assertEqual(options['radius'], 12)
        options, _ = self.launch_options(['photos', 'picture.png'])
        self.assertEqual(options['photo_path'], 'picture.png')
        for args in (['unknown'], ['files', 'picture.png'], ['files', '--dark', '--light']):
            with redirect_stderr(StringIO()), patch.object(launch, '_run') as run:
                with self.assertRaises(SystemExit) as error:
                    launch._main_locked(args, self.root)
                self.assertEqual(error.exception.code, 2)
                run.assert_not_called()


    def test_registered_photo_launch_matches_full_parser_and_checks_one_payload(self):
        calls = []
        original = App.is_available

        def checked(app, root):
            calls.append(app.id)
            return original(app, root)

        for path in ("/tmp/photo.png", "/tmp/한 글.png", "/--help", "/a\\b", "/a\nb", "//server/a"):
            with self.subTest(path=path):
                expected = self.launch_options(["photos", path])
                with patch.object(App, "is_available", checked):
                    calls.clear()
                    self.assertEqual(self.launch_options(["photos", "--", path]), expected)
                    self.assertEqual(calls, ["photos"])

    def test_photo_launch_missing_or_symlink_payload_still_rejected(self):
        path = self.root / "apps/native" / CATALOG["photos"].files[0]
        path.unlink()
        for symlink in (False, True):
            if symlink:
                path.symlink_to(self.root / "apps/native" / CATALOG["files"].files[0])
            with redirect_stderr(StringIO()), patch.object(launch, "_run") as run:
                with self.assertRaises(SystemExit) as error:
                    launch._main_locked(["photos", "--", "/tmp/photo.png"], self.root)
                self.assertEqual(error.exception.code, 2)
                run.assert_not_called()

    def test_list_and_help_still_use_full_catalog(self):
        with redirect_stdout(StringIO()) as listed, patch.object(launch, '_run') as run:
            self.assertEqual(launch._main_locked(['--list-apps'], self.root), 0)
            run.assert_not_called()
        self.assertEqual({line.split()[0] for line in listed.getvalue().splitlines()},
                         {app.id for app in CATALOG.values() if app.menu})
        with redirect_stdout(StringIO()) as help_text, patch.object(launch, '_run') as run:
            with self.assertRaises(SystemExit) as error:
                launch._main_locked(['--help'], self.root)
            self.assertEqual(error.exception.code, 0)
            run.assert_not_called()
        self.assertIn('clipboard', help_text.getvalue())
        self.assertIn('gallery', help_text.getvalue())
