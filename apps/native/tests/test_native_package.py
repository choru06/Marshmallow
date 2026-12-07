import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from pathlib import Path
from apps.native.native_package import REQUIRED, native_sources, managed_entry, bundle_lock, installed_bundle_guard


class NativePackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in REQUIRED:
            self.write(name)

    def write(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('fixture\n')
        return path

    def test_runtime_only(self):
        self.write('apps/native/tests/test_secret.py')
        self.write('apps/native/__pycache__/core.pyc')
        self.write('apps/native/qml/extra.qml')
        self.write('apps/native/qml/private.txt')
        self.write('apps/native/README.ko.md')
        files = native_sources(self.root)
        self.assertIn('source/design.json', files)
        self.assertIn('apps/native/qml/extra.qml', files)
        self.assertIn('apps/native/README.ko.md', files)
        self.assertFalse(any('/tests/' in p or '__pycache__' in p or p.endswith('private.txt') for p in files))
        self.assertTrue(all(v == self.root / k for k, v in files.items()))

    def test_missing_required(self):
        (self.root/'apps/native/qml/Processes.qml').unlink()
        with self.assertRaises(ValueError):
            native_sources(self.root)

    def test_symlink_runtime_file(self):
        path = self.root/'apps/native/core.py'
        path.unlink()
        path.symlink_to(self.root/'source/design.json')
        with self.assertRaises(ValueError):
            native_sources(self.root)

    def test_symlink_qml_directory(self):
        (self.root/'apps/native/qml/escape').symlink_to(self.root/'source', target_is_directory=True)
        with self.assertRaises(ValueError):
            native_sources(self.root)

    def test_managed_entry(self):
        entry = managed_entry(Path('/home/user/.local/share/marshmallow-standalone/0.1.0')).decode()
        self.assertIn('Exec=/usr/bin/python3 -E -s -B -m apps.native processes\n', entry)
        self.assertIn('Path=/home/user/.local/share/marshmallow-standalone/0.1.0\n', entry)
        self.assertIn('X-Marshmallow-Managed=standalone\n', entry)
        self.assertNotIn('OnlyShowIn=', entry)
        with self.assertRaises(ValueError):
            managed_entry(Path('/tmp/space path'))

    def test_shared_app_guard_blocks_mutation(self):
        base = self.root / 'marshmallow-standalone'
        base.mkdir()
        bundle = base / '0.1.0'
        bundle.mkdir()
        with installed_bundle_guard(bundle):
            with installed_bundle_guard(bundle):
                with self.assertRaises(BlockingIOError), bundle_lock(base, exclusive=True):
                    pass
        with bundle_lock(base, exclusive=True):
            with self.assertRaises(BlockingIOError), installed_bundle_guard(bundle):
                pass
        with bundle_lock(base, exclusive=True):
            pass

    def test_startup_guard_does_not_import_desktop_registration(self):
        import subprocess
        import sys
        script = """
import sys
from pathlib import Path
from apps.native.native_package import installed_bundle_guard, managed_entry
assert 'apps.native.task_launcher' not in sys.modules
with installed_bundle_guard(Path('/tmp/source-checkout')):
    assert 'apps.native.task_launcher' not in sys.modules
entry = managed_entry(Path('/home/user/bundle'))
assert 'apps.native.task_launcher' in sys.modules
assert b'X-Marshmallow-Managed=standalone' in entry
"""
        root = Path(__file__).resolve().parents[3]
        result = subprocess.run([sys.executable, "-B", "-c", script], cwd=root,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_source_guard_has_no_side_effect(self):
        with installed_bundle_guard(self.root / 'checkout'):
            self.assertFalse((self.root / 'checkout').exists())

    def test_missing_kit_component_rejected(self):
        path = self.root / 'apps/native/qml/Marshmallow/Kit/MallowWindow.qml'
        self.write(str(path.relative_to(self.root)))
        path.unlink()
        with self.assertRaises(ValueError):
            native_sources(self.root)

    def test_replaced_bundle_during_guard_rejected(self):
        base = self.root / 'marshmallow-standalone'
        base.mkdir()
        bundle = base / '0.1.0'
        bundle.mkdir()

        @contextmanager
        def replaced(*args, **kwargs):
            bundle.rename(base / 'previous')
            bundle.mkdir()
            yield

        with patch('apps.native.native_package.bundle_lock', replaced):
            with self.assertRaises(BlockingIOError), installed_bundle_guard(bundle):
                self.fail('replacement must not enter runtime')

    def test_missing_installed_bundle_rejected(self):
        base = self.root / 'marshmallow-standalone'
        base.mkdir()
        with self.assertRaises(FileNotFoundError), installed_bundle_guard(base / '0.1.0'):
            self.fail('missing bundle must not enter runtime')
