"""Compare two actual process modules with identical ordered query results."""
import argparse
import importlib.util
from pathlib import Path
import statistics
import time
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from test_process_query_partition import fixture, GROUPS


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    args = parser.parse_args()
    modules = [load(args.baseline, 'baseline'), load(args.candidate, 'candidate')]
    rows = fixture()
    for group in GROUPS:
        expected = [modules[0].filter_processes(rows, q) for q in group]
        samples = [[], []]
        for i in range(61):
            for j in (i%2, 1-i%2):
                start = time.perf_counter_ns()
                result = [modules[j].filter_processes(rows, q) for q in group]
                elapsed = (time.perf_counter_ns()-start)/1e6
                if result != expected:
                    raise ValueError('query results changed')
                if i:
                    samples[j].append(elapsed)
        print(group, [(statistics.median(s), sorted(s)[56]) for s in samples])


if __name__ == '__main__':
    main()
