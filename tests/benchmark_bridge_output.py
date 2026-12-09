#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare real bridge output() implementations; report Python peak allocations."""
import argparse
import importlib.util
import json
from pathlib import Path
import statistics
import subprocess
import time
import tracemalloc


def load(path, label):
    spec = importlib.util.spec_from_file_location(label, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    args = parser.parse_args()
    variants = {name: load(getattr(args, name), name) for name in ('baseline', 'candidate')}
    report = {}
    for size, count in ((262144, 15), (33554432, 3)):
        results = {name: [] for name in variants}
        for index in range(count):
            for name in (('baseline', 'candidate') if index % 2 == 0 else ('candidate', 'baseline')):
                value = None
                tracemalloc.start()
                start = time.perf_counter()
                try:
                    value = variants[name].output(['head', '-c', str(size), '/dev/zero'])
                    status = 'success'
                except subprocess.SubprocessError as error:
                    status = type(error).__name__
                finally:
                    elapsed = (time.perf_counter()-start)*1000
                    peak = tracemalloc.get_traced_memory()[1]/(1024*1024)
                    tracemalloc.stop()
                # Validate outside the timed region; the 32 MiB rejection
                # must be distinguished from a timeout or incomplete success.
                expected = 'SubprocessError' if name == 'candidate' and size > 8*1024*1024 else 'success'
                if status != expected or (value is not None and (len(value) != size or value.count('\0') != size)):
                    raise RuntimeError(f'unexpected {name} outcome at {size}: {status}')
                del value
                results[name].append((elapsed, peak, status))
        report[str(size)] = {name: {'median_ms': statistics.median(x[0] for x in rows),
                                    'median_peak_mib': statistics.median(x[1] for x in rows),
                                    'status': sorted({x[2] for x in rows})}
                             for name, rows in results.items()}
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
