#!/usr/bin/env python3
"""Compare actual scan_directory functions on private real-file fixtures.

python -B tests/benchmark_file_scan_parent.py --baseline /path/old/apps/native/files.py
Only run with a baseline whose shared helpers are unchanged from the candidate.
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native.files import scan_directory


def baseline_scan(path):
    spec = importlib.util.spec_from_file_location("apps.native._scan_baseline", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.scan_directory


def percentiles(values):
    ordered = sorted(values)
    return {f'p{int(q*100)}': ordered[math.ceil(q*len(ordered))-1]
            for q in (.5, .95, .99)}


def fixture(root, mode):
    folder = root / mode
    folder.mkdir()
    if mode == 'long':
        for i in range(9):
            folder /= '한글-Project-asset-' * 8 + str(i)
            folder.mkdir()
    elif mode == 'unsafe':
        folder /= 'unsafe\u202e'
        folder.mkdir()
    for i in range(5000):
        name = f'프로젝트-{i:05d}-asset{(i*23)%97}' + (
            '.blend', '.png', '.exe', '.txt', '.other', '.hidden', '.jpg', '')[i%8]
        path = folder / name
        if i%20 == 0:
            path.mkdir()
        elif i%41 == 0:
            path.symlink_to('missing')
        elif i%57 == 0:
            os.mkfifo(path)
        else:
            path.touch()
    return str(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--mode', choices=('short', 'long', 'unsafe'), required=True)
    args = parser.parse_args()
    functions = {'baseline': baseline_scan(args.baseline), 'candidate': scan_directory}
    with tempfile.TemporaryDirectory() as tmp:
        path = fixture(Path(tmp), args.mode)
        expected = functions['baseline'](path)
        assert expected == functions['candidate'](path)
        raw = {key: [] for key in functions}
        for i in range(-3, 101):
            for key in (list(functions) if i%2 == 0 else list(reversed(functions))):
                start = time.perf_counter_ns()
                actual = functions[key](path)
                elapsed = (time.perf_counter_ns() - start) / 1e6
                if actual != expected:
                    raise AssertionError('snapshot differs')
                if i >= 0:
                    raw[key].append(elapsed)
        print(json.dumps(dict(mode=args.mode, python=sys.version, units='ms per scan',
                              raw=raw, summary={k:percentiles(v) for k,v in raw.items()})))


if __name__ == '__main__':
    main()
