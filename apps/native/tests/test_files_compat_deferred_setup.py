"""Initial file scan must not import optional setup guidance."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class DeferredSetupTests(unittest.TestCase):
    def test_real_scan_and_first_explicit_compatibility_inspection(self):
        script = r"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from apps.native.files import scan_directory
from apps.native.files_compat import inspect_compat
from apps.native.files_preview import file_identity
unneeded = {'apps.compat.setup', 'apps.compat.inventory', 'apps.compat.prefixes',
            'apps.compat.engines'}
assert unneeded.isdisjoint(sys.modules), unneeded.intersection(sys.modules)
from apps.compat.tests.test_binary_details import pe
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    target = root / 'app.exe'
    target.write_bytes(pe())
    ambiguous = root / 'ambiguous.exe'
    ambiguous.write_bytes(b'MZ')
    (root / 'scene.blend').touch()
    snap = scan_directory(directory)
    expected = snap['identities'][str(target)]
    assert expected == file_identity(target.lstat())
    assert next(row for row in snap['rows'] if row['path'] == str(target))['canCompat']
    assert unneeded.isdisjoint(sys.modules), unneeded.intersection(sys.modules)
    try:
        inspect_compat(str(target), (0,)*5)
    except ValueError:
        pass
    else:
        raise AssertionError('stale identity accepted')
    assert unneeded.isdisjoint(sys.modules), unneeded.intersection(sys.modules)
    result = inspect_compat(str(target), expected, lookup=lambda _: None)
    assert unneeded.issubset(sys.modules), unneeded.difference(sys.modules)
    assert result['auto_engine'] == 'wine', result
    assert result['inspection']['format'] == 'windows-pe', result
    assert result['recommendation']['engine'] == 'wine', result
    assert result['verification'] == 'hints-only', result
    assert result['preparation']['engine'] == 'wine', result
    assert 'plan' not in result
    # The extension alone is a candidate, not enough for setup advice.
    path = str(ambiguous)
    result = inspect_compat(path, snap['identities'][path], lookup=lambda _: None)
    assert result['auto_engine'] == 'wine', result
    assert result['inspection']['format'] == 'mz-unclassified', result
    assert result['recommendation']['engine'] is None, result
    assert result['preparation'] is None and result['install_plan'] is None, result
    assert result['verification'] == 'hints-only' and 'plan' not in result, result
"""
        result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ROOT)],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_change_during_first_setup_import_is_rejected(self):
        script = r"""
import builtins, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from apps.native.files_compat import inspect_compat
from apps.native.files_preview import file_identity
assert 'apps.compat.setup' not in sys.modules
with tempfile.TemporaryDirectory() as directory:
    target = Path(directory) / 'app.exe'
    target.write_bytes(b'MZ')
    expected = file_identity(target.lstat())
    real_import = builtins.__import__
    def changed(name, *args, **kwargs):
        if name == 'apps.compat.setup':
            target.write_bytes(b'MZ changed')
        return real_import(name, *args, **kwargs)
    builtins.__import__ = changed
    try:
        try:
            inspect_compat(str(target), expected, lookup=lambda _: None)
        except ValueError as error:
            assert str(error) == 'file changed during inspection', str(error)
        else:
            raise AssertionError('changed file accepted')
    finally:
        builtins.__import__ = real_import
"""
        result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(ROOT)],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
