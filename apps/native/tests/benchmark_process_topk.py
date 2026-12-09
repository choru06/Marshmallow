"""Compare selection on separate checkout roots without Qt."""
import argparse
import importlib.util
from pathlib import Path
import random
import statistics
import time


def load(root, name):
    spec = importlib.util.spec_from_file_location(name, root / 'apps/native/processes.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    modules = [load(args.baseline, 'base'), load(args.candidate, 'new')]
    rng = random.Random(337)
    rows = [dict(pid=i, name=f'Ｃａｆｅ\u0301 작업 {rng.randrange(500)}',
                 rssBytes=rng.randrange(4096), cpuPercent=rng.choice([None, 1, 15, 80]),
                 state='S') for i in range(1, 4097)]
    for shape in ('random', 'ordered'):
        if shape == 'random':
            rng.shuffle(rows)
        else:
            rows.sort(key=lambda r: r['pid'])
        for order in ('memory', 'cpu', 'name', 'pid'):
            for n in (1, 16, 64, 128, 512):
                expected = modules[0].select_processes(rows, '', order, n)
                assert expected == modules[1].select_processes(rows, '', order, n)
                samples = [[], []]
                for i in range(35):
                    for k in ((0, 1) if i % 2 == 0 else (1, 0)):
                        start = time.perf_counter_ns()
                        modules[k].select_processes(rows, '', order, n)
                        elapsed = (time.perf_counter_ns() - start) / 1000
                        if i >= 5:
                            samples[k].append(elapsed)
                a, b = map(statistics.median, samples)
                print(shape, order, n, f'{a:.1f} → {b:.1f} µs ({a/b:.2f}x)')


if __name__ == '__main__':
    main()
