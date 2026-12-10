"""Every native Python regression module must have an unfiltered CI discovery path."""
from fnmatch import fnmatchcase
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[1]


def discovery_patterns(workflow):
    """Read the literal unittest discovery commands used by native-apps.yml."""
    patterns = set()
    for line in workflow.splitlines():
        if 'unittest' not in line or 'discover' not in line:
            continue
        tokens = shlex.split(line, comments=True)
        if '-m' not in tokens:
            continue
        start = tokens.index('-m')
        if tokens[start:start + 3] != ['-m', 'unittest', 'discover']:
            continue
        args = tokens[start + 3:]

        def option(short, long, default=None):
            for name in (short, long):
                if name in args:
                    index = args.index(name) + 1
                    if index >= len(args):
                        raise ValueError(f'missing discovery argument: {name}')
                    return args[index]
            return default

        if option('-s', '--start-directory', '.') != 'apps/native/tests':
            continue
        # Diagnostic retries using -k are not a full-module test registration.
        if any(arg == '-k' or arg.startswith('-k') for arg in args):
            continue
        patterns.add(option('-p', '--pattern', 'test*.py'))
    return patterns


def coverage(names, patterns):
    missing = sorted(name for name in names if not any(fnmatchcase(name, p) for p in patterns))
    empty = sorted(p for p in patterns if not any(fnmatchcase(name, p) for name in names))
    return missing, empty


class NativeCiDiscoveryTests(unittest.TestCase):
    def test_parse_literal_offline_and_runtime_commands(self):
        workflow = '''
          python3 -B -m unittest discover -s apps/native/tests -p 'test_files*.py' -v
          "$RUNNER_TEMP/qt/bin/python" -B -m unittest discover --start-directory apps/native/tests --pattern test_qml.py -v
          "$RUNNER_TEMP/qt/bin/python" -B -m unittest discover -s apps/native/tests -p test_only_retry.py -k test_single -v
          python3 -m unittest discover -s tests -p test_other.py
          python3 -B -m unittest discover -s apps/native/tests -v
        '''
        self.assertEqual(discovery_patterns(workflow), {'test_files*.py', 'test_qml.py', 'test*.py'})

    def test_detect_unregistered_and_empty_discoveries(self):
        self.assertEqual(coverage(['test_files_copy.py', 'test_png.py'],
                                  {'test_files*.py', 'test_removed.py'}),
                         (['test_png.py'], ['test_removed.py']))

    def test_every_native_python_test_is_registered(self):
        workflow = (ROOT / '.github/workflows/native-apps.yml').read_text(encoding='utf-8')
        names = sorted(p.name for p in (ROOT / 'apps/native/tests').glob('test_*.py'))
        self.assertTrue(names, 'native test inventory is empty')
        patterns = discovery_patterns(workflow)
        self.assertTrue(patterns, 'native discovery commands are missing')
        missing, empty = coverage(names, patterns)
        self.assertEqual((missing, empty), ([], []),
                         'register missing test modules and remove stale discovery patterns')


if __name__ == '__main__':
    unittest.main()
