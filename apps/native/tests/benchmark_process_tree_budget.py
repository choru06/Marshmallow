#!/usr/bin/env python3
"""Compare actual process tree functions from two checkout roots in separate processes."""
import argparse
import json
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path


def worker(root, shape, order):
    sys.path.insert(0, str(root))
    from apps.native.process_tree import tree_rows
    rng = random.Random(337)
    rows = []
    for i in range(1, 4097):
        parent = {'flat': 0, 'star': 1 if i > 1 else 0, 'deep': i-1,
                  'balanced': i//2, 'groups': i-1 if i%8 else 0,
                  'mixed': rng.randrange(i)}[shape]
        rows.append(dict(pid=i, parentPid=parent, name=f'Ｃａｆｅ\u0301 작업 {rng.randrange(500)}',
                         rssBytes=rng.randrange(4096), cpuPercent=rng.choice([None,1,15,80]), state='S'))
    ids = {i: dict(uid=1000, startTicks=i) for i in range(1,4097)}
    rng.shuffle(rows)
    start = time.perf_counter_ns()
    result = tree_rows(rows, ids, '', order)
    elapsed = (time.perf_counter_ns()-start)/1e6
    import hashlib
    digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return dict(ms=elapsed, digest=digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--worker', type=Path)
    parser.add_argument('--shape', choices=('flat','star','deep','balanced','groups','mixed'), default='deep')
    parser.add_argument('--order', choices=('name','memory','pid','cpu'), default='name')
    parser.add_argument('--runs', type=int, default=15)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker.resolve(), args.shape, args.order)))
        return
    if not args.baseline or not args.candidate or not 2 <= args.runs <= 100:
        parser.error('distinct checkout roots and 2–100 runs required')
    roots = [args.baseline.resolve(), args.candidate.resolve()]
    if roots[0] == roots[1]:
        parser.error('distinct checkout roots required')
    samples = [[],[]]
    digest = None
    for i in range(args.runs+1):
        for k in ([0,1] if i%2==0 else [1,0]):
            value = json.loads(subprocess.check_output([sys.executable,'-B',str(Path(__file__).resolve()),
                '--worker',str(roots[k]),'--shape',args.shape,'--order',args.order],text=True,timeout=30))
            if digest is None:
                digest = value['digest']
            if digest != value['digest']:
                raise AssertionError('output changed')
            if i:
                samples[k].append(value['ms'])
    for label, values in zip(('baseline','candidate'),samples):
        print(label, 'samples_ms=',values, 'median_ms=',statistics.median(values))


if __name__ == '__main__':
    main()
