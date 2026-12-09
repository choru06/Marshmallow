"""Compare native app launcher import paths in fresh Python processes.

Run with baseline and candidate repository roots as positional arguments.
Uses existing OS caches; no claim about physical cold storage or Qt readiness.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys

SCRIPT = """
import sys
import time
import json
sys.path.insert(0, sys.argv[1])
start = time.perf_counter_ns()
from apps.native import __main__
elapsed = (time.perf_counter_ns() - start) / 1e6
with __main__.installed_bundle_guard(sys.argv[1]):
    pass
print(json.dumps({'importMs': elapsed,
                  'nativeModules': sorted(n for n in sys.modules
                                          if n.startswith('apps.native.'))}))
"""


def sample(root):
    return json.loads(subprocess.check_output(
        [sys.executable, '-I', '-B', '-c', SCRIPT, str(root)], text=True, timeout=30))


def summary(rows):
    raw = [row['importMs'] for row in rows]
    ordered = sorted(raw)
    return {'samplesMs': raw, 'nativeModules': rows[0]['nativeModules'],
            **{name: ordered[math.ceil(q*len(ordered))-1]
               for name, q in (('p50', .5), ('p95', .95), ('p99', .99))}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    roots = [args.baseline.resolve(strict=True), args.candidate.resolve(strict=True)]
    results = [[], []]
    for i in range(104):
        for side in (i % 2, 1 - i % 2):
            row = sample(roots[side])
            if i >= 3:
                results[side].append(row)
    print(json.dumps({'python': sys.version, 'pairs': 101,
                      'baseline': summary(results[0]), 'candidate': summary(results[1])},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
