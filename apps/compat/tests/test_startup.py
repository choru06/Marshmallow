# SPDX-License-Identifier: MIT
"""Avoid unrelated imports and repeated discovery in independent invocations."""
import json
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

from apps.compat import core

ROOT = Path(__file__).resolve().parents[3]


class CompatStartupTests(unittest.TestCase):
    def test_probe_deduplicates_executables_without_cross_call_cache(self):
        calls = []
        available = set()

        def lookup(name):
            calls.append(name)
            return '/fixture/' + name if name in available else None

        expected = {spec.command for spec in core.RUNTIMES.values() if spec.command}
        expected.update(core.OPTIONAL.values())
        first = core.probe(lookup)
        self.assertEqual(Counter(calls), Counter(expected))
        self.assertEqual(first['engines']['flatpak-user']['status'], 'command-missing')
        calls.clear()
        available.update(('flatpak', 'waydroid'))
        second = core.probe(lookup)
        self.assertEqual(Counter(calls), Counter(expected))
        for alias in ('flatpak', 'flatpak-user', 'flatpak-system', 'android', 'apk'):
            self.assertEqual(second['engines'][alias]['status'], 'command-found')

    def test_doctor_help_and_plan_skip_unrelated_modules(self):
        # A fresh interpreter makes this independent of other unittest imports.
        code = """
import contextlib
import io
import json
import sys
from unittest.mock import patch
from apps.compat import __main__ as cli
with contextlib.redirect_stdout(io.StringIO()):
    args = sys.argv[1:]
    try:
        if args[0] == 'plan':
            with patch.object(cli, 'make_plan') as make_plan:
                make_plan.return_value.public.return_value = {}
                result = cli.main(args)
        else:
            result = cli.main(args)
    except SystemExit as exc:
        result = exc.code
print(json.dumps({'result': result, 'modules': sorted(sys.modules)}))
"""
        unrelated = {'apps.compat.' + name for name in
                     ('resources', 'inspect', 'catalog', 'inventory', 'prefixes')}
        for args in (['doctor'], ['--help'], ['plan', 'steam', '123']):
            with self.subTest(args=args):
                completed = subprocess.run([sys.executable, '-B', '-c', code, *args],
                                           cwd=ROOT, capture_output=True, text=True,
                                           check=True, timeout=30)
                data = json.loads(completed.stdout)
                self.assertEqual(data['result'], 0)
                self.assertFalse(unrelated.intersection(data['modules']))
