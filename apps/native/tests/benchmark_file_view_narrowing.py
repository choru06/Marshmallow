#!/usr/bin/env python3
"""Alternate clean baseline/candidate worktrees; time the real BrowserTab view."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time


def worker(root):
    sys.path.insert(0, str(root))
    from apps.native.files_tabs import BrowserTab
    # Import the identical fixture from the candidate, not a baseline-specific
    # test module. Only production code comes from the selected worktree.
    from test_files_search_narrowing import rows, snapshot, QUERIES
    tab = BrowserTab()
    tab.commit(snapshot(rows()), 'open')
    tab.category = '3d'
    tab.visible_rows('name')
    start = time.perf_counter_ns()
    result = []
    for query in QUERIES:
        tab.query = query
        result.append([row['path'] for row in tab.visible_rows('name')])
    elapsed = (time.perf_counter_ns() - start) / 1e6
    return {'ms': elapsed, 'digest': hashlib.sha256(json.dumps(result).encode()).hexdigest()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', type=Path)
    p.add_argument('--candidate', type=Path)
    p.add_argument('--worker', type=Path)
    p.add_argument('--runs', type=int, default=40)
    args = p.parse_args()
    if args.worker is not None:
        print(json.dumps(worker(args.worker.resolve())))
        return
    if not args.baseline or not args.candidate or not 2 <= args.runs <= 100:
        p.error('select distinct worktrees and 2–100 runs')
    roots = [args.baseline.resolve(), args.candidate.resolve()]
    if roots[0] == roots[1]:
        p.error('select distinct worktrees')
    samples = [[], []]
    digest = None
    for i in range(args.runs + 1):
        for j in ([0, 1] if i % 2 == 0 else [1, 0]):
            value = json.loads(subprocess.check_output(
                [sys.executable, '-B', str(Path(__file__).resolve()), '--worker', str(roots[j])],
                text=True, timeout=30))
            if digest is None:
                digest = value['digest']
            if value['digest'] != digest:
                raise ValueError('ordered output differs')
            if i:
                samples[j].append(value['ms'])
    for name, values in zip(('baseline', 'candidate'), samples):
        print(name, 'samples_ms=', values, 'median_ms=', statistics.median(values),
              'max_ms=', max(values))


if __name__ == '__main__':
    main()
