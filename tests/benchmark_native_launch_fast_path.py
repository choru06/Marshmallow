"""Compare real CLI preparation; deliberately stop before Qt starts.

Usage: python tests/benchmark_native_launch_fast_path.py OLD_MAIN.py
"""
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load(filename):
    spec = importlib.util.spec_from_file_location('apps.native._bench_launch', filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._run = lambda options, **kwargs: (vars(options), kwargs)
    return module


def summary(samples):
    values = sorted(samples)
    return {f'p{int(q*100)}': values[math.ceil(q*len(values))-1] for q in (.50,.95,.99)}


def run(old, new, mode):
    modules = {name: load(filename) for name, filename in [('baseline', old), ('candidate', new)]}
    expected = modules['baseline']._main_locked(['files'], ROOT)
    raw = {'baseline': [], 'candidate': []}
    for index in range(-5, 101):
        for name in (('baseline', 'candidate') if index % 2 == 0 else ('candidate', 'baseline')):
            start = time.perf_counter_ns()
            if mode == 'cold':
                output = subprocess.check_output([sys.executable, '-B', __file__, '--child',
                                                  str(old if name == 'baseline' else new)], cwd=ROOT)
                result = json.loads(output)
                assert result == list(expected)
            else:
                result = modules[name]._main_locked(['files'], ROOT)
                assert result == expected
            elapsed = (time.perf_counter_ns()-start)/1e6
            if index >= 0:
                raw[name].append(elapsed)
    return {'mode': mode, 'raw': raw, 'summary': {name: summary(times) for name, times in raw.items()}}


if __name__ == '__main__':
    if sys.argv[1] == '--child':
        print(json.dumps(load(Path(sys.argv[2]))._main_locked(['files'], ROOT)))
    else:
        old = Path(sys.argv[1]).resolve()
        new = ROOT / 'apps/native/__main__.py'
        print(json.dumps({'python': sys.version, 'samples': 101, 'units': 'ms',
                          'results': [run(old, new, mode) for mode in ('warm', 'cold')]}, indent=2))
