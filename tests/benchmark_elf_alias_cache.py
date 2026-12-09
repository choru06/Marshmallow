"""A/B actual ELF report: real local binaries and a bounded alias-rich sysroot."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.compat import elf_libraries as current
from apps.compat.tests.test_elf_libraries import fixture


def load(path):
    spec = importlib.util.spec_from_file_location('apps.compat._elf_benchmark', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def quantiles(values):
    ordered = sorted(values)
    return {f'p{int(q*100)}': ordered[math.ceil(q*len(values))-1] for q in (.50,.95,.99)}


def alias_fixture(folder):
    guest = folder / 'guest'
    (guest / 'lib').mkdir(parents=True, mode=0o700)
    (guest / 'usr').mkdir()
    (guest / 'usr/lib').symlink_to('../lib')
    (guest / 'lib64').symlink_to('lib')
    (guest / 'usr/lib64').symlink_to('../lib')
    names = [f'libfixture-{i:02}.so' for i in range(24)]
    for i, name in enumerate(names):
        (guest / 'lib' / name).write_bytes(fixture(names[i+1:i+2]))
    app = folder / 'app'
    app.write_bytes(fixture(names, kind=2))
    return str(app), {'sysroot': str(guest)}


def run(old, count):
    modules = {'baseline': load(old), 'candidate': current}
    with tempfile.TemporaryDirectory() as tmp:
        target, kwargs = alias_fixture(Path(tmp))
        cases = [('alias-rich', target, kwargs)]
        if platform.machine().lower() in current.NATIVE:
            for name in ('ls','python3','bash'):
                path = shutil.which(name)
                if path:
                    cases.append((name,path,{}))
        results = []
        for label,path,kwargs in cases:
            expected = modules['baseline'].library_report(path, **kwargs)
            assert not expected['limited'], 'fixture exceeded report bounds'
            calls = {}
            for key,module in modules.items():
                with patch.object(module,'read_object',wraps=module.read_object) as read:
                    assert module.library_report(path, **kwargs) == expected
                calls[key] = read.call_count
            raw = {key: [] for key in modules}
            for index in range(-5,count):
                for key in ('baseline','candidate') if index%2 == 0 else ('candidate','baseline'):
                    start = time.perf_counter_ns()
                    report = modules[key].library_report(path, **kwargs)
                    elapsed = (time.perf_counter_ns()-start)/1e6
                    assert report == expected, (label,key)
                    if index >= 0:
                        raw[key].append(elapsed)
            results.append(dict(case=label, target=path, probes=expected['probes'],
                edges=len(expected['dependencies']), objects=len(expected['objects']), read_calls=calls,
                raw=raw, summary={key:quantiles(values) for key,values in raw.items()}))
    return results


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--samples',type=int,default=101)
    args=parser.parse_args()
    if args.samples < 100:
        parser.error('at least 100 samples for p99')
    print(json.dumps(dict(python=sys.version, samples=args.samples, units='ms per report',
        results=run(args.baseline.resolve(),args.samples)),indent=2))
