"""Paired perf_event_open preparation benchmark; no GPU required."""
import argparse
import importlib.util
import os
from pathlib import Path
import statistics
import time

from apps.native import process_intel as candidate


def load(path):
    spec = importlib.util.spec_from_file_location('apps.native.intel_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def exercise(module):
    values = []
    for _ in range(64):
        try:
            fd = module._open_event(1,0,0)
            os.close(fd)
            values.append(0)
        except OSError as error:
            values.append(error.errno)
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    args = parser.parse_args()
    if not candidate._abi_supported():
        raise SystemExit('unsupported perf ABI')
    modules = (load(args.baseline), candidate)
    expected = exercise(modules[0])
    if exercise(candidate) != expected:
        raise RuntimeError('different kernel outcomes')
    samples = [[], []]
    for i in range(61):
        for j in (i%2,1-i%2):
            start = time.perf_counter_ns()
            result = exercise(modules[j])
            elapsed = (time.perf_counter_ns()-start)/1e6
            if result != expected:
                raise RuntimeError('different kernel outcomes')
            if i:
                samples[j].append(elapsed)
    print('kernel outcomes', sorted(set(expected)))
    print('64 syscall p50/p95 ms', [(statistics.median(s),sorted(s)[56]) for s in samples])


if __name__ == '__main__':
    main()
