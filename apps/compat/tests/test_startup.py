# SPDX-License-Identifier: MIT
"""Avoid unrelated imports and repeated discovery in independent invocations."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from apps.compat import core

ROOT = Path(__file__).resolve().parents[3]
CLI_MODULES = """
import contextlib
import io
import json
import sys
from apps.compat import __main__ as cli

stdout = io.StringIO()
with contextlib.redirect_stdout(stdout):
    try:
        result = cli.main(sys.argv[1:])
    except SystemExit as exc:
        result = exc.code
print(json.dumps({
    'result': result,
    'stdout': stdout.getvalue(),
    'modules': [name.removeprefix('apps.compat.') for name in sys.modules
                if name.startswith('apps.compat.')],
}))
"""


class CompatStartupTests(unittest.TestCase):
    def run_cli(self, *args):
        # Use a fresh interpreter so unittest discovery cannot mask eager imports.
        completed = subprocess.run([sys.executable, '-B', '-c', CLI_MODULES, *args],
                                   cwd=ROOT, capture_output=True, text=True,
                                   check=True, timeout=30)
        result = json.loads(completed.stdout)
        self.assertEqual(result['result'], 0, completed.stderr)
        return result['stdout'], set(result['modules'])

    def test_probe_deduplicates_executables_without_cross_call_cache(self):
        calls = []
        available = {}

        def lookup(name):
            calls.append(name)
            return available.get(name)

        expected = {spec.command for spec in core.RUNTIMES.values() if spec.command}
        expected.update(core.OPTIONAL.values())
        first = core.probe(lookup)
        self.assertEqual(Counter(calls), Counter(expected))
        self.assertEqual(first['engines']['flatpak-user']['status'], 'command-missing')
        self.assertEqual(first['engines']['native-elf']['status'], 'file-required')
        self.assertEqual(first['verification'], 'presence-only')

        calls.clear()
        available.update(flatpak=os.path.abspath('flatpak'), waydroid=os.path.abspath('waydroid'),
                         wine='relative/wine')
        second = core.probe(lookup)
        self.assertEqual(Counter(calls), Counter(expected))
        for alias in ('flatpak', 'flatpak-user', 'flatpak-system', 'bottles-flatpak', 'android', 'apk'):
            self.assertEqual(second['engines'][alias]['status'], 'command-found')
        self.assertEqual(second['engines']['wine']['status'], 'command-missing')

    def test_probe_rechecks_files_in_the_same_path(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, PATH=directory):
            binary = Path(directory) / 'flatpak'
            self.assertEqual(core.probe()['engines']['flatpak']['status'], 'command-missing')
            binary.touch(mode=0o700)
            self.assertEqual(core.probe()['engines']['flatpak-user']['status'], 'command-found')
            binary.unlink()
            self.assertEqual(core.probe()['engines']['flatpak-system']['status'], 'command-missing')

    def test_doctor_help_and_python_plan_skip_unrelated_modules(self):
        unrelated = {'resources', 'inspect', 'catalog', 'inventory', 'prefixes',
                     'launch_profile', 'experience', 'setup', 'runtime_manager',
                     'package_readiness', 'elf_launch', 'vm', 'vm_profiles', 'vm_backup', 'qmp'}
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'tool.py'
            target.write_text('raise SystemExit("preview must not run the script")\n', encoding='utf-8')
            commands = (('doctor',), ('--help',), ('plan', '--help'), ('catalog', '--help'),
                        ('runtime', '--help'), ('vm', '--help'), ('plan', 'python', str(target)))
            for args in commands:
                with self.subTest(args=args):
                    stdout, modules = self.run_cli(*args)
                    self.assertFalse(unrelated & modules, unrelated & modules)
                    if args == ('doctor',):
                        self.assertEqual(json.loads(stdout)['verification'], 'presence-only')
                    if len(args) == 3:
                        plan = json.loads(stdout)
                        self.assertEqual(plan['engine'], 'python')
                        self.assertEqual(plan['argv'][1:], [str(target.resolve())])

    def test_subcommand_help_loads_only_its_parser_choices(self):
        stdout, modules = self.run_cli('runtime', 'readiness', '--help')
        self.assertIn('{waydroid,android,apk,flatpak,flatpak-user,flatpak-system}', stdout)
        self.assertIn('package_readiness', modules)
        self.assertFalse({'catalog', 'experience', 'launch_profile', 'runtime_manager', 'qmp'} & modules)

        stdout, modules = self.run_cli('catalog', 'rate', '--help')
        self.assertIn('{untested,works,partial,fails}', stdout)
        self.assertIn('experience', modules)
        self.assertFalse({'catalog', 'launch_profile', 'package_readiness', 'runtime_manager', 'qmp'} & modules)

    def test_explicit_cli_imports_keep_existing_bindings(self):
        from apps.compat.__main__ import Catalog, PrefixManager, flatpak_inventory, read_host_memory
        from apps.compat import catalog, inventory, prefixes, resources

        self.assertIs(Catalog, catalog.Catalog)
        self.assertIs(PrefixManager, prefixes.PrefixManager)
        self.assertIs(flatpak_inventory, inventory.flatpak_inventory)
        self.assertIs(read_host_memory, resources.read_host_memory)