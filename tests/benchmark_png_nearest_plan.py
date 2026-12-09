"""Compare complete validated nearest PNG decoding/encoding, not just a row."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import random
import struct
import sys
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native import files_png_preview as current

CASES = {
    'identity': (1024, 768, 6, 1024),
    '4k': (4096, 4096, 6, 1024),
    'large-stream': (4608, 4096, 6, 1024),
    'irregular': (3840, 2160, 6, 1024),
    'coprime': (3001, 1800, 6, 1024),
    '8k-wide': (8192, 1024, 6, 1024),
    'small': (96, 64, 2, 64),
}


def load(path):
    spec = importlib.util.spec_from_file_location('apps.native._png_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(width, height, color):
    rng = random.Random(81)
    bpp = current.CHANNELS[color]
    tile_width = min(width, 509) if width > 1024 else width
    rows = [b'\0' + (rng.randbytes(tile_width*bpp) * ((width + tile_width - 1)//tile_width))[:width*bpp]
            for _ in range(4)]
    # Deterministic nonuniform sample rows, repeated vertically to fit the
    # compressed input bound even at large dimensions. No full raster.
    encoder = zlib.compressobj(1)
    compressed = bytearray()
    for y in range(height):
        compressed.extend(encoder.compress(rows[y % len(rows)]))
    compressed.extend(encoder.flush())
    return (current.SIGNATURE + current._chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, color, 0, 0, 0))
            + current._chunk(b'IDAT', compressed) + current._chunk(b'IEND', b''))


def quantiles(values):
    sorted_values = sorted(values)
    return {f'p{int(q*100)}': sorted_values[math.ceil(q*len(values))-1] for q in (.5,.95,.99)}


def run(old, case):
    width, height, color, edge = CASES[case]
    data = fixture(width, height, color)
    expected = old.stream_png_preview(data, edge)
    raw = {'baseline': [], 'candidate': []}
    for i in range(-5, 101):
        for label in ('baseline','candidate') if i%2==0 else ('candidate','baseline'):
            module = old if label == 'baseline' else current
            start = time.perf_counter_ns()
            result = module.stream_png_preview(data, edge)
            elapsed = (time.perf_counter_ns()-start)/1e6
            assert result == expected
            if i >= 0:
                raw[label].append(elapsed)
    return dict(case=case, width=width, height=height, color=color, compressed_bytes=len(data),
                output=list(expected[1:]), raw=raw, summary={k:quantiles(v) for k,v in raw.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--case', choices=CASES, required=True)
    args = parser.parse_args()
    print(json.dumps(dict(python=sys.version, zlib=zlib.ZLIB_VERSION, units='ms', samples=101, warmups=5,
                          result=run(load(args.baseline), args.case)), indent=2))
