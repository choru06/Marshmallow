# SPDX-License-Identifier: MIT
"""Compare real PATH lookups in two compat core revisions, without launching apps.

Usage: python3 tests/benchmark_compat_probe.py BASE_TREE CANDIDATE_TREE
"""
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time


def load_probe(tree, package):
    # Use the actual package in an isolated namespace for each revision so
    # relative imports and the runtime registry behave as they do in the CLI.
    init = Path(tree).resolve() / 'apps' / 'compat' / '__init__.py'
    spec = spec_from_file_location(package, init)
    module = module_from_spec(spec)
    sys.modules[package] = module
    spec.loader.exec_module(module)
    return import_module(f'{package}.core').probe


def main():
    if len(sys.argv) != 3:
        raise SystemExit('usage: benchmark_compat_probe.py BASE_TREE CANDIDATE_TREE')
    probes = [load_probe(tree, f'_compat_benchmark_{index}')
              for index, tree in enumerate(sys.argv[1:])]
    with tempfile.TemporaryDirectory() as tmp:
        directories = [Path(tmp) / str(i) for i in range(32)]
        for directory in directories:
            directory.mkdir()
        path = os.pathsep.join(map(str, directories))

        def lookup(name):
            return shutil.which(name, path=path)

        for scenario in ('missing', 'mixed'):
            if scenario == 'mixed':
                for name in ('wine', 'flatpak', 'steam'):
                    binary = directories[-1] / name
                    binary.touch(mode=0o755)
            counts, results = [], []
            for probe in probes:
                calls = []

                def counted_lookup(name):
                    calls.append(name)
                    return lookup(name)

                results.append(probe(counted_lookup))
                counts.append(len(calls))
            if results[0] != results[1]:
                raise RuntimeError('different reports')

            samples = [[], []]
            for i in range(101):
                for index in (i % 2, 1 - i % 2):
                    start = time.perf_counter_ns()
                    probes[index](lookup)
                    samples[index].append((time.perf_counter_ns() - start) / 1e6)
            percentiles = []
            for batch in samples:
                ordered = sorted(batch)
                percentiles.append([ordered[math.ceil(len(ordered) * p) - 1] for p in (.5, .95, .99)])
            print(json.dumps({'scenario': scenario, 'lookups': counts, 'unit': 'ms',
                              'baseline': samples[0], 'candidate': samples[1],
                              'percentiles': percentiles}))


if __name__ == '__main__':
    main()