import re
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from pathlib import Path
from apps.native.native_package import REQUIRED, SHARED_KIT_FILES, native_sources, managed_entry, bundle_lock, installed_bundle_guard


class NativePackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in REQUIRED | SHARED_KIT_FILES:
            self.write(name)

    def write(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('fixture\n')
        return path

    def test_runtime_only(self):
        self.write('apps/native/tests/test_secret.py')
        self.write('apps/compat/tests/test_secret.py')
        self.write('apps/compat/__pycache__/core.pyc')
        self.write('apps/native/__pycache__/core.pyc')
        self.write('apps/native/qml/extra.qml')
        self.write('apps/native/qml/private.txt')
        self.write('apps/native/README.ko.md')
        files = native_sources(self.root)
        self.assertIn('source/design.json', files)
        self.assertEqual({name for name in files if name.startswith('apps/native/icons/')},
                         {f'apps/native/icons/{name}.svg' for name in ('files', 'notes', 'photos')})
        self.assertIn('apps/native/bundle_guard.py', files)
        self.assertIn('apps/compat/core.py', files)
        self.assertIn('apps/native/files_compat.py', files)
        self.assertIn('apps/native/qml/FilesCompatDialog.qml', files)
        self.assertIn('apps/native/qml/CompatCenter.qml', files)
        self.assertIn('apps/native/compat_host.py', files)
        self.assertIn('apps/native/compat_center.py', files)
        self.assertIn('apps/native/compat_discovery.py', files)
        self.assertIn('apps/native/compat_launcher.py', files)
        self.assertIn('apps/native/compat_wine.py', files)
        self.assertIn('apps/compat/setup.py', files)
        self.assertIn('apps/compat/runtime_manager.py', files)
        self.assertIn('apps/compat/binary_details.py', files)
        self.assertIn('apps/compat/elf_launch.py', files)
        self.assertIn('apps/compat/elf_libraries.py', files)
        self.assertIn('apps/native/qml/CompatElfLibrariesPanel.qml', files)
        self.assertIn('apps/compat/launch_profile.py', files)
        self.assertIn('apps/compat/scoped_inventory.py', files)
        self.assertIn('apps/native/qml/CompatScopedDialog.qml', files)
        self.assertIn('apps/compat/package_readiness.py', files)
        self.assertIn('apps/native/qml/CompatPackageReadinessPanel.qml', files)
        self.assertIn('apps/native/qml/CompatLaunchProfileFields.qml', files)
        self.assertIn('apps/compat/experience.py', files)
        self.assertIn('apps/compat/components.py', files)
        self.assertIn('apps/native/qml/CompatComponentPanel.qml', files)
        self.assertIn('apps/native/qml/CompatRepairDialog.qml', files)
        self.assertIn('apps/native/qml/CompatWineRecipeEditor.qml', files)
        self.assertIn('apps/native/qml/CompatExperiencePanel.qml', files)
        self.assertIn('apps/native/qml/CompatDiagnosticDialog.qml', files)
        self.assertIn('apps/native/qml/CompatDependencySummary.qml', files)
        self.assertIn('apps/native/qml/CompatSetupDialog.qml', files)
        self.assertIn('apps/compat/vm.py', files)
        self.assertIn('apps/compat/vm_profiles.py', files)
        self.assertIn('apps/compat/firmware.py', files)
        self.assertIn('apps/compat/tpm.py', files)
        self.assertIn('apps/compat/qmp.py', files)
        self.assertIn('apps/compat/qcow.py', files)
        self.assertIn('apps/compat/vm_backup.py', files)
        for name in ('backup', 'energy', 'engines', 'graphics', 'measurement', 'pressure', 'scopes'):
            self.assertIn(f'apps/compat/{name}.py', files)
        self.assertIn('apps/native/qml/CompatVMControlDialog.qml', files)
        self.assertIn('apps/native/compat_vm.py', files)
        self.assertIn('apps/native/qml/CompatVMDialog.qml', files)
        self.assertIn('apps/native/qml/CompatDiscoveryDialog.qml', files)
        self.assertIn('apps/native/qml/extra.qml', files)
        self.assertIn('apps/native/README.ko.md', files)
        self.assertFalse(any('/tests/' in p or '__pycache__' in p or p.endswith('private.txt') for p in files))
        self.assertTrue(all(v == self.root / k for k, v in files.items()))

    def test_missing_required(self):
        (self.root/'apps/native/qml/Processes.qml').unlink()
        with self.assertRaises(ValueError):
            native_sources(self.root)

    def test_missing_photos_runtime_rejected(self):
        for name in ('photo_history.py', 'photos.py', 'photos_host.py', 'photos_launcher.py',
                     'qml/Photos.qml', 'qml/PhotosTools.qml'):
            with self.subTest(name=name):
                relative = 'apps/native/' + name
                self.write(relative).unlink()
                try:
                    with self.assertRaises(ValueError) as missing:
                        native_sources(self.root)
                    self.assertIn(relative, str(missing.exception))
                finally:
                    self.write(relative)

    def test_missing_pdf_render_cache_rejected(self):
        relative = 'apps/native/pdf_render_cache.py'
        self.write(relative).unlink()
        with self.assertRaisesRegex(ValueError, relative):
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
        spaced_entry = managed_entry(Path('/tmp/space path')).decode()
        self.assertIn(r'Path=/tmp/space\spath' + '\n', spaced_entry)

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

    def test_source_guard_has_no_side_effect(self):
        with installed_bundle_guard(self.root / 'checkout'):
            self.assertFalse((self.root / 'checkout').exists())

    def test_missing_kit_component_rejected(self):
        path = self.root / 'apps/native/qml/Marshmallow/Kit/MallowWindow.qml'
        self.write(str(path.relative_to(self.root)))
        path.unlink()
        with self.assertRaises(ValueError):
            native_sources(self.root)

    def test_incomplete_or_symlinked_shared_kit_rejected(self):
        shared = 'companion-shell/mallow-kit/MallowAction.qml'
        path = self.root / shared
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'MallowAction.qml'):
            native_sources(self.root)
        path.symlink_to(self.root / 'source/design.json')
        with self.assertRaisesRegex(ValueError, 'MallowAction.qml'):
            native_sources(self.root)

    def test_shared_kit_is_owned_by_shell_payload_only(self):
        self.assertTrue(SHARED_KIT_FILES.isdisjoint(native_sources(self.root)))

    def test_all_first_party_windows_use_mallowkit(self):
        from apps.native.app_catalog import CATALOG
        root = Path(__file__).resolve().parents[3]
        for app in CATALOG.values():
            with self.subTest(app=app.id):
                qml = (root / 'apps/native/qml' / app.qml).read_text(encoding='utf-8')
                self.assertRegex(qml, r'(?m)^import Marshmallow[.]Kit(?: [0-9.]+)? *$')
                first_object = re.search(r'(?m)^([A-Z][A-Za-z0-9_]*) *[{]', qml)
                self.assertIsNotNone(first_object)
                self.assertEqual(first_object.group(1), 'MallowWindow')

    def test_kit_files_are_all_required(self):
        root = Path(__file__).resolve().parents[3]
        kit = root / 'apps/native/qml/Marshmallow/Kit'
        actual = {path.relative_to(root).as_posix() for path in kit.iterdir()
                  if path.suffix in ('.qml', '.js') or path.name == 'qmldir'}
        self.assertEqual(actual, {name for name in REQUIRED if name.startswith(
            'apps/native/qml/Marshmallow/Kit/')})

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

        with patch('apps.native.bundle_guard.bundle_lock', replaced):
            with self.assertRaises(BlockingIOError), installed_bundle_guard(bundle):
                self.fail('replacement must not enter runtime')

    def test_missing_installed_bundle_rejected(self):
        base = self.root / 'marshmallow-standalone'
        base.mkdir()
        with self.assertRaises(FileNotFoundError), installed_bundle_guard(base / '0.1.0'):
            self.fail('missing bundle must not enter runtime')

    def test_missing_bundle_guard_rejected(self):
        relative = 'apps/native/bundle_guard.py'
        self.write(relative).unlink()
        with self.assertRaisesRegex(ValueError, relative):
            native_sources(self.root)

    def test_guard_reexport_and_launch_import_boundary(self):
        from apps.native import bundle_guard
        self.assertIs(bundle_lock, bundle_guard.bundle_lock)
        self.assertIs(installed_bundle_guard, bundle_guard.installed_bundle_guard)
        import subprocess
        import sys
        root = Path(__file__).resolve().parents[3]
        script = """
import sys
from apps.native import __main__ as launch
from apps.native import bundle_guard
assert launch.installed_bundle_guard is bundle_guard.installed_bundle_guard
assert 'apps.native.native_package' not in sys.modules
assert 'apps.native.task_launcher' not in sys.modules
"""
        commands = (
            ['-I', '-B', '-c', f'import sys\nsys.path.insert(0, {str(root)!r})\n' + script],
            ['-E', '-s', '-B', '-c', script],
        )
        for command in commands:
            with self.subTest(mode=command[0]):
                result = subprocess.run([sys.executable, *command], cwd=root,
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_symlink_bundle_rejected(self):
        base = self.root / 'marshmallow-standalone'
        base.mkdir()
        bundle = base / '0.1.0'
        bundle.mkdir()
        link = base / 'link'
        link.symlink_to(bundle, target_is_directory=True)
        with self.assertRaises(ValueError), installed_bundle_guard(link):
            self.fail('symlink must not enter runtime')
