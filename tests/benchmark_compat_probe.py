# SPDX-License-Identifier: MIT
"""Compare real PATH lookups in two compat core revisions, without launching apps.
Usage: python3 tests/benchmark_compat_probe.py BASE_TREE CANDIDATE_TREE
"""
import ast
import json
import math
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


def load(tree):
    path = Path(tree)/'apps/compat/core.py'
    nodes = ast.parse(path.read_text(encoding='utf-8')).body
    selected = [n for n in nodes if
                (isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name in ('Runtime', 'probe'))
                or (isinstance(n, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id in ('RUNTIMES', 'OPTIONAL') for t in n.targets))]
    scope = {'os': os, 'shutil': shutil, 'dataclass': dataclass, '__name__': __name__}
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(path), 'exec'), scope)
    return scope['probe']


def main():
    if len(sys.argv) != 3:
        raise SystemExit('usage: benchmark_compat_probe.py BASE_TREE CANDIDATE_TREE')
    probes = [load(tree) for tree in sys.argv[1:]]
    with tempfile.TemporaryDirectory() as tmp:
        dirs = [Path(tmp)/str(i) for i in range(32)]
        for p in dirs:
            p.mkdir()
        path = os.pathsep.join(map(str, dirs))
        for scenario in ('missing', 'mixed'):
            if scenario == 'mixed':
                for name in ('wine', 'flatpak', 'steam'):
                    p = dirs[-1]/name
                    p.touch()
                    p.chmod(0o755)
            counts, results = [], []
            for probe in probes:
                calls = []

                def lookup(name):
                    calls.append(name)
                    return shutil.which(name, path=path)

                results.append(probe(lookup))
                counts.append(len(calls))
            if results[0] != results[1]:
                raise RuntimeError('different reports')
            samples = [[], []]
            for i in range(101):
                for j in (i % 2, 1 - i % 2):
                    start = time.perf_counter_ns()
                    probes[j](lambda name: shutil.which(name, path=path))
                    samples[j].append((time.perf_counter_ns()-start)/1e6)
            print(json.dumps({'scenario': scenario, 'lookups': counts, 'unit': 'ms',
                              'baseline': samples[0], 'candidate': samples[1],
                              'percentiles': [[sorted(s)[math.ceil(len(s)*p)-1]
                                               for p in (.5, .95, .99)] for s in samples]}))


if __name__ == '__main__':
    main()
