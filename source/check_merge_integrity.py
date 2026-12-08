#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Detect unresolved loss of unilateral changes inside newly introduced merges."""
import argparse
import os
from pathlib import Path
import subprocess
import sys


class Git:
    def __init__(self, root):
        self.root = root

    def run(self, *args, allowed=(0,)):
        result = subprocess.run(['git', *args], cwd=self.root, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False,
                                env={**os.environ, 'GIT_NO_REPLACE_OBJECTS': '1'})
        if result.returncode not in allowed:
            raise ValueError(f'git {args[0]} failed: {os.fsdecode(result.stderr).strip()}')
        return result.stdout

    def commit(self, ref):
        return self.run('rev-parse', '--verify', '--end-of-options', ref + '^{commit}').strip().decode('ascii')

    def changed(self, old, new):
        # NUL separation preserves arbitrary Git paths, including tabs/newlines.
        return set(self.run('diff-tree', '-r', '--no-commit-id', '--no-renames',
                            '--name-only', '-z', old, new, '--').split(b'\0')) - {b''}

    def automatic(self, left, right):
        # Git's own rename/conflict handling avoids guessing from path names.
        output = self.run('merge-tree', '--write-tree', '--name-only', '--no-messages',
                          '-z', left, right, allowed=(0, 1)).split(b'\0')
        return output[0].decode('ascii'), set(output[1:]) - {b''}


def inspect(git, base, head):
    base, head = git.commit(base), git.commit(head)
    losses, skipped = [], []
    for line in git.run('rev-list', '--parents', '--merges', head, '--not', base).splitlines():
        commit, *parents = line.decode('ascii').split()
        if len(parents) != 2:
            skipped.append((commit, 'not a two-parent merge'))
            continue
        left, right = parents
        bases = git.run('merge-base', '--all', left, right, allowed=(0, 1)).splitlines()
        if len(bases) != 1:
            skipped.append((commit, 'no unique merge base'))
            continue
        ancestor = bases[0].decode('ascii')
        # A path changed on exactly one side but restored to the ancestor in
        # the merge. A later modification is left to review, not called lost.
        candidates = (git.changed(ancestor, left) ^ git.changed(ancestor, right))
        candidates -= git.changed(ancestor, commit)
        candidates -= git.changed(commit, head)
        if not candidates:
            continue
        automatic, conflicts = git.automatic(left, right)
        # Only flag paths Git would preserve and does not report as conflicts.
        # This includes new/deleted files, mode changes and ordinary edits.
        for path in sorted(candidates & git.changed(ancestor, automatic) - conflicts):
            losses.append((commit, path))
    return losses, skipped


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, help='previous main or PR base commit')
    parser.add_argument('--head', default='HEAD')
    parser.add_argument('--repo', type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    if args.base and set(args.base) == {'0'}:
        print('No previous commit (initial push); merge integrity check skipped.')
        return 0
    try:
        losses, skipped = inspect(Git(args.repo), args.base, args.head)
    except (OSError, ValueError) as error:
        print(f'Merge integrity check failed: {error}', file=sys.stderr)
        return 2
    for commit, reason in skipped:
        print(f'Manual review needed for {commit}: {reason}', file=sys.stderr)
    for commit, path in losses:
        print(f'{commit}: unilateral change lost: {os.fsdecode(path)!r}', file=sys.stderr)
    if losses:
        print(f'{len(losses)} unresolved path losses; reconcile the merge before submission.', file=sys.stderr)
        return 1
    print('No unresolved unilateral merge losses detected.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
