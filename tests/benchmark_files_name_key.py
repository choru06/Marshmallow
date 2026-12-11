#!/usr/bin/env python3
"""Compare revision-matched natural-key sorting and real directory scans."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import random
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.native import files


def load(path):
    spec = importlib.util.spec_from_file_location("apps.native._name_key_baseline", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def percentiles(raw):
    values = sorted(raw)
    return {f'p{int(q*100)}': values[math.ceil(q*len(values))-1] for q in (.5,.95,.99)}


def compare(functions, expected):
    raw = {key: [] for key in functions}
    for i in range(-4,101):
        for key in (list(functions) if i%2 == 0 else list(reversed(functions))):
            start = time.perf_counter_ns()
            result = functions[key]()
            elapsed = (time.perf_counter_ns() - start) / 1e6
            assert result == expected
            if i >= 0:
                raw[key].append(elapsed)
    return dict(raw=raw, summary={k:percentiles(v) for k,v in raw.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path,
                        help='baseline files.py; shared dependencies must match')
    args = parser.parse_args()
    base = load(args.baseline)
    rng = random.Random(78)
    for _ in range(30000):
        name = ''.join(rng.choices('abcXYZ0123456789가가힣éßİ.０１٢\u0301',k=rng.randrange(160)))
        assert base._name_key(name) == files._name_key(name)
    fixtures = {
        'plain': ['텍스처-'+''.join(rng.choices('abcdef',k=14))+'.png' for i in range(5000)],
        'numeric': [f'asset-{i:05d}-texture-{(i*37)%100}.png' for i in range(5000)]
    }
    fixtures['mixed'] = [fixtures['plain'][i] if i%3 else fixtures['numeric'][i] for i in range(5000)]
    results = {}
    for name, rows in fixtures.items():
        rng.shuffle(rows)
        results[name] = compare({'baseline':lambda:sorted(rows,key=base._name_key),
                                 'candidate':lambda:sorted(rows,key=files._name_key)},
                                sorted(rows,key=base._name_key))
    with tempfile.TemporaryDirectory() as tmp:
        for name in fixtures['mixed']:
            (Path(tmp)/name).touch()
        results['directory'] = compare({'baseline':lambda:base.scan_directory(tmp),
                                        'candidate':lambda:files.scan_directory(tmp)},
                                       base.scan_directory(tmp))
    print(json.dumps(dict(python=sys.version, units='ms per operation',
                          samples=101, results=results),indent=2))


if __name__ == '__main__':
    main()
