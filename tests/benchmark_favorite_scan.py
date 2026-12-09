#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare actual descriptor-scoped favorite scans in two clean worktrees.

Usage: python3 -B tests/benchmark_favorite_scan.py BASELINE CANDIDATE
A new scan per sample, OS caches not dropped; no GUI or IPC measurement.
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time


def revision(root):
    if subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain',
                                '--untracked-files=no'], text=True).strip():
        raise ValueError('tracked checkout changes: ' + str(root))
    return subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()


def load(root, label):
    path = root / 'companion-shell/favorite_folders.py'
    spec = importlib.util.spec_from_file_location(label, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stats(values):
    ordered = sorted(values)
    return {f'p{p}': ordered[math.ceil(len(ordered) * p / 100) - 1] for p in (50, 95, 99)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--samples', type=int, default=100)
    args = parser.parse_args()
    if not 100 <= args.samples <= 1000:
        parser.error('samples must be 100–1000')
    roots = {key: getattr(args, key).resolve() for key in ('baseline','candidate')}
    revisions = {key: revision(root) for key, root in roots.items()}
    if len(set(revisions.values())) != 2:
        raise ValueError('select two different revisions')
    # The extension-only workload imports recent_files but never invokes
    # its text-ranking functions. Both use the baseline helper here.
    sys.path.insert(0, str(roots['baseline'] / 'companion-shell'))
    import recent_files  # noqa: F401
    modules = {key: load(root, key) for key, root in roots.items()}
    samples = {key: [] for key in modules}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for _ in range(5):
            root /= '프로젝트_렌더링_' * 8
            root.mkdir()
        for i in range(4096):
            (root / (f'asset-{i}.blend' if i % 8 == 0 else f'asset-{i}.png')).touch()
        for name in ('a.ＢＬＥＮＤ','a..blend','a.','한글.blend','bad\n.blend','bad\u202e.blend'):
            (root / name).touch()
        (root / 'link.blend').symlink_to(root / 'asset-0.blend')
        os.mkfifo(root / 'fifo.blend')
        os.close(os.open(os.fsencode(root) + b'/bad\xff.blend', os.O_WRONLY | os.O_CREAT, 0o600))

        def scan(module):
            rows, limited, skipped = module.scan_folder(str(root), [], '.blend', 5000)
            return sorted(rows), limited, skipped

        expected = scan(modules['baseline'])
        if expected[1] or len(expected[0]) != 515 or expected[2] != 3:
            raise RuntimeError('invalid baseline observations')
        for i in range(args.samples):
            for key in (('baseline','candidate') if i % 2 == 0 else ('candidate','baseline')):
                start = time.perf_counter_ns()
                result = scan(modules[key])
                elapsed = (time.perf_counter_ns() - start) / 1e6
                if result != expected:
                    raise RuntimeError('scan mismatch: ' + key)
                samples[key].append(elapsed)
    if any(revision(root) != revisions[key] for key, root in roots.items()):
        raise RuntimeError('checkout changed')
    print(json.dumps({'scope':'descriptor-scoped scan and result sort, no UI',
                      'python':platform.python_version(), 'platform':platform.platform(),
                      'revisions':revisions, 'rows':len(expected[0]), 'skipped':expected[2],
                      'samples':args.samples, 'raw':samples,
                      'percentiles':{key:stats(values) for key,values in samples.items()}}, indent=2))


if __name__ == '__main__':
    main()
