"""Compare only /proc/stat read + CPU-row parsing from two source revisions.

Run: python3 tests/benchmark_process_cpu_rows.py OLD_TREE NEW_TREE
No Qt imports, GPU sampling or real application startup. Percentiles are
of per-read means within alternating batches, not individual request latency.
"""
import ast
import json
import math
import re
import sys
import tempfile
import time
from pathlib import Path


def load(tree):
    path = Path(tree)/'apps/native/process_resources.py'
    parsed = ast.parse(path.read_text(encoding='utf-8'))
    names = {'_read', '_parse_cpu_fields', 'parse_cpu', 'read_cpu_rows'}
    module = ast.Module(body=[node for node in parsed.body
                              if isinstance(node, ast.FunctionDef) and node.name in names],
                        type_ignores=[])
    scope = {'Path': Path, 're': re}
    exec(compile(module, str(path), 'exec'), scope)
    return scope['read_cpu_rows']


def percentile(samples, fraction):
    return sorted(samples)[math.ceil(len(samples)*fraction)-1]


def main():
    if len(sys.argv) != 3:
        raise SystemExit('usage: benchmark_process_cpu_rows.py OLD_TREE NEW_TREE')
    functions = [load(tree) for tree in sys.argv[1:]]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for cores in (8, 64, 256):
            text = 'cpu 19 23 39 100 30 1 2 3 4 5\n' + ''.join(
                f'cpu{i} 12345678 0 2345678 98765432 123 0 1234 0 0 0\n'
                for i in range(cores)) + 'intr 0\n'
            (root/'stat').write_text(text, encoding='ascii')
            if functions[0](root) != functions[1](root):
                raise RuntimeError('different rows')
            repeats = 8 if cores == 256 else 30
            samples = [[], []]
            for i in range(101):
                for j in (i % 2, 1 - i % 2):
                    start = time.perf_counter_ns()
                    for _ in range(repeats):
                        functions[j](root)
                    samples[j].append((time.perf_counter_ns()-start)/repeats/1e6)
            print(json.dumps({'cores': cores, 'unit': 'ms/read (batch mean)',
                              'repeats': repeats, 'baseline': samples[0], 'candidate': samples[1],
                              'percentiles': [[percentile(s, p) for p in (.5, .95, .99)]
                                              for s in samples]}))


if __name__ == '__main__':
    main()
