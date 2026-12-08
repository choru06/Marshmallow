# SPDX-License-Identifier: MIT
import unittest
from unittest.mock import Mock, patch

from apps.compat.core import CompatError
from apps.compat.runtime_manager import build_install_plan, apply_install, package_version


def report(manager='apt', guidance='curated-hints'):
    def row(engine, package, status='command-missing', install=True):
        return {'engine': engine, 'package': package, 'status': status,
                'install_argv': ['sudo', manager, 'install', package] if install and package else []}
    return {'distribution': {'id': 'ubuntu', 'version': '24.04', 'variant': ''},
            'architecture': 'x86_64', 'package_manager': manager, 'package_guidance': guidance,
            'engines': [row('wine', 'wine'), row('android', 'waydroid', install=False),
                        row('qemu-arm', 'qemu-user'), row('qemu-aarch64', 'qemu-user'),
                        row('java', 'default-jre', 'command-found', False),
                        row('appimage', '', 'file-required', False), row('ruby', 'ruby')]}


def resolve(name):
    return {'path': '/usr/bin/' + name, 'identity': ['/usr/bin/' + name, 1, 2, 0, 33188, 3, 4, 5]}


class RuntimeManagerTests(unittest.TestCase):
    def test_batch_deduplicates_and_skips_present_commands(self):
        plan = build_install_plan(report(), ['qemu-arm', 'wine', 'java', 'qemu-aarch64', 'wine'], resolve=resolve)
        self.assertEqual(plan['packages'], ['qemu-user', 'wine'])
        self.assertEqual(plan['skipped'], ['java'])
        self.assertEqual(plan['argv'], ['/usr/bin/sudo', '--', '/usr/bin/apt-get', '--no-remove',
                                        '-o', 'APT::Get::Assume-Yes=false', 'install', 'qemu-user', 'wine'])
        self.assertTrue(plan['can_apply'])
        self.assertEqual(plan, build_install_plan(report(), list(reversed(plan['engines'])), resolve=resolve))
        self.assertIn(plan['digest'], plan['apply_command'])

    def test_no_partial_install_or_unknown_ids(self):
        plan = build_install_plan(report(), ['android', 'wine', 'appimage'], resolve=resolve)
        self.assertFalse(plan['can_apply'])
        self.assertEqual(plan['argv'], [])
        self.assertEqual(plan['blocked'], ['android', 'appimage'])
        for bad in ([], ['--help'], ['wine;sh'], ['wine'] * 65, 'wine'):
            with self.subTest(bad=bad), self.assertRaises(CompatError):
                build_install_plan(report(), bad, resolve=resolve)

    def test_manual_and_missing_system_tools_are_blocked(self):
        for info, resolver in ((report('pacman'), resolve), (report(guidance='manual-only'), resolve),
                               (report(), lambda _: None)):
            result = build_install_plan(info, ['wine'], resolve=resolver)
            self.assertFalse(result['can_apply'])
            self.assertFalse(result['apply_command'])

    def test_apply_rebuilds_and_passes_fixed_argv_no_shell(self):
        plan = build_install_plan(report(), ['ruby', 'wine'], resolve=resolve)
        runner = Mock()
        runner.return_value.returncode = 9
        with patch('apps.compat.runtime_manager.os.geteuid', return_value=1000):
            result = apply_install(['wine', 'ruby'], plan['digest'], reporter=report, resolve=resolve,
                                   runner=runner, terminal=True)
        self.assertEqual(result, 9)
        self.assertEqual(runner.call_args.args[0], plan['argv'])
        self.assertFalse(runner.call_args.kwargs['shell'])
        self.assertFalse(runner.call_args.kwargs['check'])
        self.assertNotIn('LD_PRELOAD', runner.call_args.kwargs['env'])

    def test_apply_rejects_stale_status_tool_identity_and_no_terminal(self):
        plan = build_install_plan(report(), ['wine'], resolve=resolve)
        changed = report()
        changed['engines'][0]['status'] = 'command-found'
        def new_tool(name):
            tool = resolve(name)
            tool['identity'][-1] += 1
            return tool
        for reporter, resolver, terminal in ((lambda: changed, resolve, True), (report, new_tool, True),
                                              (report, resolve, False)):
            runner = Mock()
            with patch('apps.compat.runtime_manager.os.geteuid', return_value=1000), self.assertRaises(CompatError):
                apply_install(['wine'], plan['digest'], reporter=reporter, resolve=resolver,
                              runner=runner, terminal=terminal)
            runner.assert_not_called()
        with patch('apps.compat.runtime_manager.os.geteuid', return_value=0), self.assertRaises(CompatError):
            apply_install(['wine'], plan['digest'], reporter=report, resolve=resolve, runner=Mock(), terminal=True)

    def test_version_is_package_metadata_not_binary_version(self):
        cases = [('apt', 'ii \t9.0~test-1\tamd64\n', '9.0~test-1', 'amd64'),
                 ('dnf', '0:9.0-1\tx86_64\n', '0:9.0-1', 'x86_64'),
                 ('pacman', 'wine 9.0-1\n', '9.0-1', '')]
        for manager, raw, version, arch in cases:
            with self.subTest(manager=manager):
                runner = Mock(return_value=('ok', raw))
                result = package_version(report(manager), 'wine', resolve=resolve, runner=runner)
                self.assertEqual(result['versions'], [{'version': version, 'architecture': arch}])
                self.assertEqual(result['verification'], 'package-metadata-only')
                self.assertEqual(runner.call_args.args[0][-1], 'wine')

    def test_version_unavailable_or_malformed_not_installed_claim(self):
        for status, raw in (('query-failed', ''), ('timeout', ''), ('ok', 'garbage'),
                            ('ok', 'rc \t9.0\tamd64\n'), ('ok', 'ii \t<bad>\tamd64\n')):
            result = package_version(report(), 'wine', resolve=resolve, runner=lambda *a, **k: (status, raw))
            self.assertEqual(result['versions'], [])
            self.assertNotEqual(result['status'], 'reported-installed')
        runner = Mock()
        result = package_version(report(), 'appimage', resolve=resolve, runner=runner)
        self.assertEqual(result['status'], 'no-package-mapping')
        runner.assert_not_called()

    def test_package_plan_and_version_reject_invalid_package_metadata(self):
        info = report()
        info['engines'][0]['package'] = '--root'
        with self.assertRaises(CompatError):
            build_install_plan(info, ['wine'], resolve=resolve)
        with self.assertRaises(CompatError):
            package_version(info, 'wine', resolve=resolve, runner=Mock())


if __name__ == '__main__':
    unittest.main()
