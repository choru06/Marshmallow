"""Paired QMP framing microbenchmark, no QEMU process needed."""
import argparse
import importlib.util
import json
from pathlib import Path
import statistics
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from test_qmp_transport_boundary import Fragmented


def load(path, name):
    # Keep the real relative .core import for both modules.
    spec = importlib.util.spec_from_file_location('apps.compat.' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    args = parser.parse_args()
    modules = [load(args.baseline, 'baseline'), load(args.candidate, 'candidate')]
    data = b'{"data":"' + b'x' * (65536-11) + b'"}\n'
    for chunk in (1, 64, 4096):
        samples = [[], []]
        for i in range(10 if chunk == 1 else 31):
            for j in (i%2, 1-i%2):
                c = modules[j].QMPClient(Fragmented(data, chunk))
                start = time.perf_counter_ns()
                value = c.message(time.clock_gettime(time.CLOCK_BOOTTIME)+10)
                elapsed = (time.perf_counter_ns()-start)/1e6
                if value != json.loads(data):
                    raise ValueError('different decoded result')
                if i:
                    samples[j].append(elapsed)
        print(chunk, [statistics.median(x) for x in samples])


if __name__ == '__main__':
    main()
