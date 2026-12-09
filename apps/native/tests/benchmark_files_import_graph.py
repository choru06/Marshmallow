"""Compare cold Python interpreter import work without measuring Qt or startup.

Run as: python apps/native/tests/benchmark_files_import_graph.py BASELINE_ROOT CANDIDATE_ROOT
Both directories must contain complete repository trees. Repeated fresh interpreters
use the OS's existing cache; this is not a cold-filesystem test.
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

SCRIPT = """
import json
import sys
import time
sys.path.insert(0, sys.argv[1])
start = time.perf_counter_ns()
from apps.native import files
elapsed = time.perf_counter_ns() - start
print(json.dumps({'importMs': elapsed / 1e6,
                  'compatModules': sorted(n for n in sys.modules
                                          if n.startswith('apps.compat.'))}))
"""


def sample(root):
    result = subprocess.check_output([sys.executable, '-I', '-B', '-c', SCRIPT, str(root)],
                                     timeout=30, text=True)
    return json.loads(result)


def percentiles(samples):
    ordered = sorted(samples)
    return {key: ordered[math.ceil(p * len(ordered))-1]
            for key, p in (('p50', .5), ('p95', .95), ('p99', .99))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    roots = [args.baseline.resolve(strict=True), args.candidate.resolve(strict=True)]
    results = [[], []]
    module_sets = [None, None]
    for i in range(104):
        for j in (i % 2, 1 - i % 2):
            item = sample(roots[j])
            if module_sets[j] is None:
                module_sets[j] = item['compatModules']
            elif module_sets[j] != item['compatModules']:
                raise RuntimeError('non-repeatable module graph')
            if i >= 3:
                results[j].append(item['importMs'])
    print(json.dumps({
        'runsPerSide': 101, 'python': sys.version,
        'baseline': {'modules': module_sets[0], 'timingsMs': percentiles(results[0]),
                     'samplesMs': results[0]},
        'candidate': {'modules': module_sets[1], 'timingsMs': percentiles(results[1]),
                      'samplesMs': results[1]},
        'removedModules': sorted(set(module_sets[0]) - set(module_sets[1])),
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
