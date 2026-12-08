#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the integrity check with real Git objects and merge trees."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))
from check_merge_integrity import Git, inspect, main


class MergeIntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')
        self.write('shared', 'base\n')
        self.write('remove', 'delete me\n')
        self.write('mode', 'mode\n')
        self.base = self.commit('base')

    def git(self, *args, codes=(0,)):
        result = subprocess.run(['git', *args], cwd=self.root, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False)
        self.assertIn(result.returncode, codes, result.stderr.decode(errors='replace'))
        return result.stdout.decode('ascii').strip()

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def branch(self, name, start):
        self.git('switch', '-qc', name, start)

    def fixture(self):
        self.branch('left', self.base)
        self.write('left', 'left\n')
        left = self.commit('left')
        self.branch('right', self.base)
        self.write('shared', 'right edit\n')
        self.write('new\nfile', 'right addition\n')
        (self.root / 'remove').unlink()
        (self.root / 'mode').chmod(0o755)
        right = self.commit('right')
        return left, right

    def make_merge(self, left, right, tree):
        return self.git('commit-tree', self.git('rev-parse', tree + '^{tree}'), '-p', left, '-p', right, '-m', 'merge')

    def losses(self, base, head):
        result, skipped = inspect(Git(self.root), base, head)
        self.assertEqual(skipped, [])
        return result

    def test_clean_merge_passes(self):
        left, right = self.fixture()
        self.git('switch', '-q', 'left')
        self.git('merge', '--no-ff', '--no-edit', right)
        self.assertEqual(self.losses(self.base, self.git('rev-parse', 'HEAD')), [])

    def test_dropped_right_changes_include_add_delete_edit_mode_and_newline(self):
        left, right = self.fixture()
        bad = self.make_merge(left, right, left)
        self.assertEqual({path for _, path in self.losses(left, bad)},
                         {b'shared', b'new\nfile', b'remove', b'mode'})
        self.assertEqual(main(['--repo', str(self.root), '--base', left, '--head', bad]), 1)

    def test_dropped_left_change_is_detected(self):
        left, right = self.fixture()
        bad = self.make_merge(left, right, right)
        self.assertEqual(self.losses(left, bad), [(bad, b'left')])

    def test_nested_bad_merge_is_detected_even_after_normal_commit(self):
        left, right = self.fixture()
        bad = self.make_merge(left, right, left)
        self.branch('after', bad)
        self.write('unrelated', 'new\n')
        head = self.commit('after merge')
        self.assertEqual(len(self.losses(left, head)), 4)

    def test_followup_repair_and_old_history_are_not_flagged(self):
        left, right = self.fixture()
        bad = self.make_merge(left, right, left)
        self.branch('repair', bad)
        self.git('checkout', right, '--', 'shared', 'new\nfile', 'mode')
        (self.root / 'remove').unlink()
        fixed = self.commit('repair')
        self.assertEqual(self.losses(left, fixed), [])
        self.assertEqual(self.losses(bad, fixed), [])

    def test_conflict_resolution_does_not_hide_unrelated_loss(self):
        self.branch('left', self.base)
        self.write('shared', 'left\n')
        left = self.commit('left')
        self.branch('right', self.base)
        self.write('shared', 'right\n')
        self.write('only-right', 'right\n')
        right = self.commit('right')
        bad = self.make_merge(left, right, left)
        self.assertEqual(self.losses(left, bad), [(bad, b'only-right')])

    def test_rename_with_other_side_edit_is_not_flagged(self):
        self.branch('left', self.base)
        self.git('mv', 'shared', 'renamed')
        left = self.commit('rename')
        self.branch('right', self.base)
        self.write('shared', 'right\n')
        right = self.commit('edit')
        self.git('switch', '-q', 'left')
        self.git('merge', '--no-ff', '--no-edit', right)
        head = self.git('rev-parse', 'HEAD')
        self.assertEqual((self.root / 'renamed').read_text(), 'right\n')
        self.assertEqual(self.losses(left, head), [])

    def test_same_file_disjoint_edits_are_not_silently_dropped(self):
        lines = [f'line {i}\n' for i in range(30)]
        self.write('shared', ''.join(lines))
        base = self.commit('long file')
        self.branch('left', base)
        self.write('shared', 'left\n' + ''.join(lines[1:]))
        left = self.commit('left edits start')
        self.branch('right', base)
        self.write('shared', ''.join(lines[:-1]) + 'right\n')
        right = self.commit('right edits end')
        for chosen in (left, right):
            with self.subTest(chosen=chosen):
                bad = self.make_merge(left, right, chosen)
                self.assertEqual(self.losses(base, bad), [(bad, b'shared')])
        self.git('switch', '-q', 'left')
        self.git('merge', '--no-ff', '--no-edit', right)
        self.assertEqual(self.losses(base, self.git('rev-parse', 'HEAD')), [])
        self.assertEqual((self.root / 'shared').read_text(), 'left\n' + ''.join(lines[1:-1]) + 'right\n')

    def test_same_file_conflict_or_identical_edits_are_not_flagged(self):
        self.branch('left', self.base)
        self.write('shared', 'left\n')
        left = self.commit('left')
        self.branch('right', self.base)
        self.write('shared', 'right\n')
        right = self.commit('right')
        bad = self.make_merge(left, right, left)
        self.assertEqual(self.losses(self.base, bad), [])
        self.branch('same', self.base)
        self.write('shared', 'left\n')
        self.write('unrelated', 'keep\n')
        same = self.commit('same edit')
        merged = self.make_merge(left, same, same)
        self.assertEqual(self.losses(self.base, merged), [])

    def test_ordinary_intentional_revert_not_flagged(self):
        self.write('shared', 'new\n')
        changed = self.commit('change')
        self.git('revert', '--no-edit', changed)
        self.assertEqual(self.losses(self.base, self.git('rev-parse', 'HEAD')), [])

    def test_missing_history_returns_error(self):
        self.assertEqual(main(['--repo', str(self.root), '--base', 'not-a-ref']), 2)

    def test_bulk_regression_fixture_reports_111_lost_paths(self):
        self.branch('left', self.base)
        self.write('intended', 'intentional fix\n')
        left = self.commit('narrow fix')
        self.branch('right', self.base)
        for i in range(111):
            self.write(f'prior/{i:03}.py', f'fix {i}\n')
        right = self.commit('previous improvements')
        bad = self.make_merge(left, right, left)
        self.assertEqual(len(self.losses(left, bad)), 111)


if __name__ == '__main__':
    unittest.main()
