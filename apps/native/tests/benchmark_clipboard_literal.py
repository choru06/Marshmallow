"""Compare exact clipboard search on two checkout roots (no GUI)."""
import argparse
import importlib.util
from pathlib import Path
import statistics
import sys
import time


def load(root, name):
    spec = importlib.util.spec_from_file_location(name, root / 'apps/native/clipboard_history.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def fixture(module):
    history = module.History(lambda: 0)
    for i in range(40):
        pattern = ('한글😀 café K e\u0301 ' + str(i) + ' ').encode()
        history.add('text', pattern * (32768 // len(pattern)))
    return history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    histories = [fixture(load(root, name)) for root, name in
                 ((args.baseline, 'base'), (args.candidate, 'new'))]
    for query in ('missing', '없는 글', '😀', 'café'):
        samples = [[], []]
        for i in range(110):
            for k in ([0, 1] if i % 2 == 0 else [1, 0]):
                start = time.perf_counter_ns()
                histories[k].view(query, literal=True)
                elapsed = (time.perf_counter_ns() - start) / 1e6
                if i >= 10:
                    samples[k].append(elapsed)
        print(query, 'p50 ms', [round(statistics.median(s), 4) for s in samples],
              'p99 ms', [round(sorted(s)[98], 4) for s in samples])


if __name__ == '__main__':
    main()
