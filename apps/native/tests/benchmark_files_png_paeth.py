"""Paired full PNG-stream benchmark, using the exact old module."""
import argparse
import importlib.util
import statistics
import time
from pathlib import Path
from apps.native import files_png_preview as candidate
from apps.native.tests.test_files_png_paeth import fixture, make_png


def exhaustive():
    # Scalar check of the original specification and the translated stb math.
    for a in range(256):
        for b in range(256):
            lo, hi = (a,b) if a < b else (b,a)
            for c in range(256):
                pa,pb,pc = abs(b-c),abs(a-c),abs(a+b-2*c)
                want = a if pa <= pb and pa <= pc else b if pb <= pc else c
                threshold = 3*c-(a+b)
                got = hi if threshold <= lo else lo if hi <= threshold else c
                if got != want:
                    raise AssertionError((a,b,c,want,got))
    print('exhaustive: 16777216 identical triples')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--exhaustive', action='store_true')
    args = parser.parse_args()
    if args.exhaustive:
        exhaustive()
    spec = importlib.util.spec_from_file_location('apps.native.png_baseline',args.baseline)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    for kind in ('random','smooth','mixed'):
        data = make_png(fixture(2048,128,4,kind),4)
        expected = old.stream_png_preview(data,512)
        samples = [[],[]]
        for i in range(12):
            for j in (i%2,1-i%2):
                start = time.perf_counter_ns()
                result = (old,candidate)[j].stream_png_preview(data,512)
                elapsed = (time.perf_counter_ns()-start)/1e6
                if result != expected:
                    raise RuntimeError('different complete PNG output')
                if i:
                    samples[j].append(elapsed)
        print(kind,len(data),[(statistics.median(s),max(s)) for s in samples])


if __name__ == '__main__':
    main()
