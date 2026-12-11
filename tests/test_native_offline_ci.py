"""An unrelated offline failure must not suppress the remaining evidence."""
import os
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory
import textwrap
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/native-apps.yml'


def step(source, name):
    start = source.index('      - name: ' + name + '\n')
    end = source.find('\n      - name: ', start + 1)
    return source[start:] if end < 0 else source[start:end]


class OfflineContractsTests(unittest.TestCase):
    def setUp(self):
        self.source = WORKFLOW.read_text(encoding='utf-8')
        self.script = textwrap.dedent(step(self.source, 'Offline core contracts').split('        run: |\n', 1)[1])
        self.commands = [line for line in self.script.splitlines()
                         if line.startswith(('python3 ', 'node '))]
        self.assertGreater(len(self.commands), 10)

    def run_contracts(self, failures):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / 'log'
            # Run the exact workflow shell with deterministic stand-ins for
            # test commands; no dependency installation or actual CI side effects.
            for name in ('python3', 'node'):
                stub = root / name
                stub.write_text('#!/bin/bash\nprintf "%s\\n" "${0##*/} $*" >> "$LOG"\n'
                                'for failure in $FAILURES; do\n'
                                '  if [[ "$*" == *"$failure"* ]]; then exit 7; fi\n'
                                'done\nexit 0\n')
                stub.chmod(0o700)
            result = subprocess.run(['/bin/bash', '--noprofile', '--norc', '-eo', 'pipefail', '-c', self.script],
                                    env=dict(os.environ, PATH=directory + ':/usr/bin:/bin',
                                             LOG=str(log), FAILURES=' '.join(failures)),
                                    cwd=root, capture_output=True, text=True, timeout=15)
            expected = [' '.join(shlex.split(command)) for command in self.commands]
            self.assertEqual(log.read_text().splitlines(), expected)
            return result

    def test_all_commands_pass(self):
        self.assertEqual(self.run_contracts([]).returncode, 0)

    def test_early_and_middle_failures_do_not_skip_later_commands(self):
        for failures in (['test_app_catalog.py'], ['test_files*.py'],
                         ['test_app_catalog.py', 'test_video_webvtt*.py']):
            with self.subTest(failures=failures):
                result = self.run_contracts(failures)
                self.assertNotEqual(result.returncode, 0)
                for failure in failures:
                    self.assertIn(failure, result.stdout)

    def test_last_failure_remains_failure(self):
        self.assertNotEqual(self.run_contracts(['--test']).returncode, 0)

    def test_qt_setup_and_smoke_depend_on_actual_prerequisites(self):
        self.assertIn("if: ${{ !cancelled() && steps.checkout.outcome == 'success' }}",
                      step(self.source, 'Prepare required Qt runtime'))
        self.assertIn("if: ${{ !cancelled() && steps.qt_runtime.outcome == 'success' }}",
                      step(self.source, 'Installed standalone smoke with Qt Essentials'))
        self.assertIn('        id: checkout\n', self.source)

    def test_qt_prerequisite_contracts_are_independently_gated(self):
        condition = "if: ${{ !cancelled() && steps.qt_runtime.outcome == 'success' }}"
        for name, command, count in (
                ('Qt BLEND thumbnail contracts', 'test_qt_files_blend_thumbnail_fast.py', 1),
                ('Qt file manager contracts', 'test_files*.py', 1),
                # Future delivery plus the archive-host and process-refresh Qt contracts.
                ('Qt queued completion contracts', 'test_future_delivery_qt.py', 3),
                ('Qt queued completion benchmark', 'benchmark_future_delivery --samples 100', 1)):
            with self.subTest(name=name):
                block = step(self.source, name)
                self.assertIn(condition, block)
                self.assertIn(command, block)
                self.assertEqual(block.count('"$RUNNER_TEMP/mallowkit-qt/bin/python"'), count)


if __name__ == '__main__':
    unittest.main()
