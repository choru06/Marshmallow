"""Real JPEG and bounded marker stress tests; one case per process."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
from io import BytesIO
import random
import struct
import sys
import time
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native.files_preview import jpeg_single_scan_dimensions


def load(path):
    spec = importlib.util.spec_from_file_location('apps.native._jpeg_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.jpeg_single_scan_dimensions


def fixture(case):
    if case in ('large-gray', 'large-rgb', 'small', 'progressive'):
        w,h = (640,480) if case == 'small' else (4608,4096)
        mode = 'RGB' if case == 'large-rgb' else 'L'
        channels = 3 if mode == 'RGB' else 1
        data = random.Random(82).randbytes(w*h*channels)
        im = Image.frombytes(mode,(w,h),data)
        stream = BytesIO()
        im.save(stream, 'JPEG', quality=75, progressive=case=='progressive')
        return stream.getvalue()
    prefix = (b'\xff\xd8\xff\xc0' + struct.pack('>H B H H B BBB', 11, 8, 4096, 4608, 1, 1, 0x11, 0)
              + b'\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00')
    if case == 'dense':
        return prefix + b'\xff\x00\xff\xff\xd7'*100000 + b'\xff\xd9'
    if case == 'fill':
        return prefix[:3]+b'\xff'*524288+prefix[3:]+b'\xff\xd9'
    if case == 'sparse':
        return prefix + b'x'*(10*1024*1024) + b'\xff\xd9'
    raise ValueError(case)


def quantiles(values):
    sorted_values = sorted(values)
    return {f'p{int(q*100)}': sorted_values[math.ceil(q*len(values))-1] for q in (.5,.95,.99)}


def run(old, case):
    data = fixture(case)
    expected = old(data)
    raw = {'baseline': [], 'candidate': []}
    for i in range(-5,101):
        for label in ('baseline','candidate') if i%2==0 else ('candidate','baseline'):
            func = old if label=='baseline' else jpeg_single_scan_dimensions
            start = time.perf_counter_ns()
            result = func(data)
            elapsed = (time.perf_counter_ns()-start)/1e6
            assert result == expected
            if i>=0:
                raw[label].append(elapsed)
    return dict(case=case,bytes=len(data),result=expected,raw=raw,
                summary={k:quantiles(v) for k,v in raw.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--case', choices=['large-gray','large-rgb','small','progressive','dense','fill','sparse'], required=True)
    args=parser.parse_args()
    print(json.dumps(dict(python=sys.version,pillow=Image.__version__,samples=101,warmups=5,units='ms',
                          result=run(load(args.baseline),args.case)),indent=2))
