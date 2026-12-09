import argparse
import importlib.util
import json
from pathlib import Path
import statistics
import tempfile
import time


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description='Paired real-filesystem disk ranking benchmark')
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    args = parser.parse_args()
    modules = [load(args.baseline, 'baseline'), load(args.candidate, 'candidate')]
    for scenario in ('mixed', 'ties'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for i in range(8000):
                folder = root / str(i // 1000)
                folder.mkdir(exist_ok=True)
                p = folder / f'{i:05}.blend'
                if scenario == 'mixed' and i % 20 == 0:
                    p.write_bytes(b'x' * (4096 * (1 + i % 9)))
                else:
                    p.touch()
            expected = modules[0].scan(root)
            if not expected['complete']:
                raise RuntimeError('incomplete baseline')
            samples = [[], []]
            for i in range(22):
                for j in (i % 2, 1 - i % 2):
                    start = time.perf_counter_ns()
                    result = modules[j].scan(root)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    if result != expected:
                        raise RuntimeError('changed ordered scan result')
                    if i:
                        samples[j].append(elapsed)
            print(json.dumps({'scenario': scenario, 'entries': expected['counters']['entries'],
                              'baseline_p50_ms': statistics.median(samples[0]),
                              'candidate_p50_ms': statistics.median(samples[1]),
                              'baseline_p95_ms': sorted(samples[0])[19],
                              'candidate_p95_ms': sorted(samples[1])[19]}))


if __name__ == '__main__':
    main()
