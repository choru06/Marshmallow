#!/usr/bin/env python3
"""Compare catalog preparation using the same Fontconfig/synthetic names.

Run: python -B tests/benchmark_font_catalog_validation.py --baseline /tmp/old/font_catalog.py
The baseline module uses current unchanged storage dependencies; storage is not opened.
"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.native import font_catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('apps.native._baseline_font_catalog', args.baseline)
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    real = []
    if shutil.which('fc-list'):
        real = list(dict.fromkeys(n for line in subprocess.check_output(
            ['fc-list', ':', 'family'], text=True).splitlines() for n in line.split(',')))
    seeds = real or ['Noto Sans', 'Café Sans', '한글 글꼴', 'TeX Gyre']
    large = [f'{seeds[i%len(seeds)]} {i:04d}' for i in range(4096)]
    long = [f'한글 프로젝트 렌더링 에셋 '+('광택 조명 그림자 텍스처 데이터 '*9)+f'{i:04d}' for i in range(4096)]
    fixtures = {'capacity':large, 'long':long,
                'mixed_invalid':large+['',None,'\u202e evil','a'*257,'\n',*large[:500]]}
    if real:
        fixtures['fontconfig'] = real
    results = {}
    functions = {'baseline':baseline.catalog, 'candidate':font_catalog.catalog}
    for label, names in fixtures.items():
        expected = baseline.catalog(names)
        raw = {key:[] for key in functions}
        for i in range(-5,101):
            for key in (list(functions) if i%2==0 else list(reversed(functions))):
                start = time.perf_counter_ns()
                result = functions[key](names)
                elapsed = (time.perf_counter_ns()-start)/1e6
                assert result == expected
                if i>=0:
                    raw[key].append(elapsed)
        results[label] = dict(input_count=len(names), returned=len(expected[0]), raw=raw,
            summary={key:{f'p{int(q*100)}':sorted(values)[math.ceil(q*len(values))-1] for q in (.5,.95,.99)}
                     for key,values in raw.items()})
    print(json.dumps(dict(python=sys.version, samples=101, units='ms per catalog',
                          scope='CPU preparation after font enumeration',results=results),indent=2))


if __name__ == '__main__':
    main()
