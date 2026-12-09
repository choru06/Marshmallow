"""Select-all must stop at the first proven batch overflow."""
import random
import unittest

from apps.native.files_batch import select_all_trash_files, trash_candidates
from apps.native.files_batch_copy import MAX_BATCH
from apps.native.files_copy_selection import CopySelection


def fixture(n):
    paths = [f'/home/test/project/scene{i}.blend' for i in range(n)]
    snapshot = {'directoryIdentity': (1, 2, 3),
                'mutationIdentities': {p: (1, i, 3) for i, p in enumerate(paths)},
                'identities': {p: (1, i, 3, 4, 5) for i, p in enumerate(paths)}}
    rows = [{'path': p, 'canTrash': True, 'kind': 'file'} for p in paths]
    return snapshot, rows, CopySelection(snapshot, rows)


class TrashSelectionCostTests(unittest.TestCase):
    def test_overflow_is_bounded_and_preserves_selection(self):
        s, r, c = fixture(5000)
        c.paths = ('old',)
        calls = []
        self.assertFalse(select_all_trash_files(s, r, c, lambda p: calls.append(p) or True))
        self.assertEqual(len(calls), MAX_BATCH+1)
        self.assertEqual(c.paths, ('old',))

    def test_exact_and_empty(self):
        for n in (0, 1, MAX_BATCH-1, MAX_BATCH, MAX_BATCH+1):
            s, r, c = fixture(n)
            c.paths = ('old',)
            self.assertEqual(select_all_trash_files(s, r, c, lambda p: True), 0<n<=MAX_BATCH)
            self.assertEqual(c.paths, tuple(c.allowed) if 0<n<=MAX_BATCH else ('old',))

    def test_mixed_random_parity(self):
        rng = random.Random(413)
        for _ in range(250):
            s, r, c = fixture(rng.randrange(500))
            c.paths = ('old',)
            for row in r:
                if rng.randrange(4)==0:
                    row['canTrash'] = False
                if rng.randrange(4)==0:
                    c.allowed[row['path']] = 'directory'
                if rng.randrange(10)==0:
                    s['mutationIdentities'].pop(row['path'], None)
            r += rng.choices(r, k=20) if r else []
            rng.shuffle(r)
            yes = {p for p in c.allowed if rng.randrange(3)}
            old = CopySelection({}, [])
            old.allowed, old.paths = c.allowed.copy(), c.paths
            self.assertEqual(old.select_all_files(trash_candidates(s, r, yes.__contains__)),
                             select_all_trash_files(s, r, c, yes.__contains__))
            self.assertEqual(c.paths, old.paths)

    def test_invalid_snapshot(self):
        s, r, c = fixture(200)
        c.paths = ('old',)
        s['directoryIdentity'] = None
        self.assertFalse(select_all_trash_files(s, r, c, lambda p: self.fail('called')))
        self.assertEqual(c.paths, ('old',))
