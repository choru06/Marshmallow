"""Paired select-all path-policy microbenchmark; no filesystem I/O."""
from pathlib import Path
import statistics
import time

from apps.native.files_batch import select_all_trash_files
from apps.native.tests.test_files_trash_selection_cost import fixture


def baseline(snapshot, rows, selection, supported):
    identities = snapshot['mutationIdentities']
    candidates = {row['path']: identities[row['path']] for row in rows
                  if row.get('canTrash') is True and row['path'] in identities
                  and supported(row['path'])}
    return selection.select_all_files(candidates)


def main():
    s, r, c = fixture(5000)
    home = Path('/home/test')
    standard = home/'.local/share/Trash'
    private = home/'.local/share/marshmallow/files-trash'
    def supported(p):
        a = Path(p)
        if a.is_relative_to(standard) or a.is_relative_to(private):
            return False
        b = Path(p)
        return home in b.parents and not b.is_relative_to(standard) and not b.is_relative_to(private)
    for name, support in [('all', supported), ('sparse', lambda p: p.endswith('00.blend') and supported(p))]:
        samples = [[], []]
        expected = baseline(s, r, c, support)
        for i in range(32):
            for j in (i%2, 1-i%2):
                fn = (baseline, select_all_trash_files)[j]
                start = time.perf_counter_ns()
                result = fn(s, r, c, support)
                elapsed = (time.perf_counter_ns()-start)/1e6
                if result != expected:
                    raise RuntimeError('different selection result')
                if i:
                    samples[j].append(elapsed)
        print(name, [(statistics.median(x), sorted(x)[29]) for x in samples])


if __name__ == '__main__':
    main()
