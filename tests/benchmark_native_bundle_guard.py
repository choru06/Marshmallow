"""Paired fresh-process import + installed bundle guard benchmark (not GUI startup)."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import time


CODE = """import time,sys
start=time.perf_counter_ns()
from apps.native.app_catalog import CATALOG, available_apps
from {module} import installed_bundle_guard
with installed_bundle_guard(sys.argv[1]):
    pass
print(time.perf_counter_ns()-start, int('apps.native.task_launcher' in sys.modules))
"""


def percentiles(values):
    values = sorted(values)
    return {f'p{int(q*100)}_ms': round(values[math.ceil(q*len(values))-1]/1e6, 3)
            for q in (.5, .95, .99)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path, help='checkout before guard split')
    parser.add_argument('candidate', type=Path, help='checkout with guard split')
    parser.add_argument('--pairs', type=int, default=101)
    parser.add_argument('--warmup', type=int, default=10)
    args = parser.parse_args()
    if args.pairs < 1 or args.warmup < 0:
        parser.error('pairs must be positive and warmup nonnegative')
    roots = {'baseline': args.baseline.resolve(), 'candidate': args.candidate.resolve()}
    modules = {'baseline': 'apps.native.native_package', 'candidate': 'apps.native.bundle_guard'}
    samples = {key: {'guard': [], 'process': [], 'installer_imports': 0} for key in roots}
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / 'marshmallow-standalone' / '1.0'
        bundle.mkdir(parents=True)
        for i in range(args.pairs + args.warmup):
            order = ('baseline', 'candidate') if i % 2 == 0 else ('candidate', 'baseline')
            for key in order:
                command = [sys.executable, '-E', '-s', '-B', '-c',
                           CODE.format(module=modules[key]), str(bundle)]
                start = time.perf_counter_ns()
                result = subprocess.check_output(command, cwd=roots[key], text=True, timeout=30)
                elapsed = time.perf_counter_ns() - start
                guard, installer = map(int, result.split())
                if i >= args.warmup:
                    samples[key]['guard'].append(guard)
                    samples[key]['process'].append(elapsed)
                    samples[key]['installer_imports'] += installer
    print(json.dumps({
        'pairs': args.pairs, 'warmup_pairs': args.warmup,
        'results': {key: {'guard': percentiles(value['guard']),
                          'process': percentiles(value['process']),
                          'installer_imports': value['installer_imports']}
                    for key, value in samples.items()}
    }, indent=2))


if __name__ == '__main__':
    main()
