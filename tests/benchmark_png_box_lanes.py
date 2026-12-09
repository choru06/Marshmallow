"""Real PNG box decoding/encoding, each strip cache starts empty."""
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
sys.path.insert(0,str(ROOT))
from apps.native import files_png_box as current, files_png_preview as png

CASES = {
    'rgb-4k-wide': (4096,256,2,None),
    'rgba-4k-wide': (4096,256,6,255),
    'rgba-8k-wide': (8192,256,6,127),
    'rgba-mixed': (4096,256,6,None),
    'rgb-3x': (3072,192,2,None),
    'rgb-4k-square': (4096,4096,2,None),
    'rgb-large-stream': (8192,2050,2,None),
}


def fixture(width,height,color,alpha):
    rng = random.Random(71)
    channels = png.CHANNELS[color]
    tile = rng.randbytes(509*channels)
    raw = bytearray((tile*((width+508)//509))[:width*channels])
    if alpha is not None:
        raw[channels-1::channels] = bytes((alpha,))*width
    encoder = zlib.compressobj(1)
    compressed = bytearray()
    for y in range(height):
        # Change a pixel on every row: no repeated-strip shortcut.
        raw[0] = y & 255
        raw[channels] = (y >> 8) & 255
        compressed.extend(encoder.compress(b'\0'+raw))
    compressed.extend(encoder.flush())
    return (png.SIGNATURE + png._chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,color,0,0,0))
            + png._chunk(b'IDAT',compressed)+png._chunk(b'IEND',b''))


def load(path):
    spec=importlib.util.spec_from_file_location('apps.native._box_baseline',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def quant(raw):
    ordered=sorted(raw)
    return [ordered[math.ceil(q*len(raw))-1] for q in (.5,.95,.99)]


def run(old,case):
    width,height,color,alpha=CASES[case]
    data=fixture(width,height,color,alpha)
    def decode(module):
        png.BoxSampler=module.BoxSampler
        return png.stream_png_preview(data,sampling='box')
    try:
        expected=decode(old)
        raw={'baseline':[],'candidate':[]}
        for i in range(-5,101):
            for key in ('baseline','candidate') if i%2==0 else ('candidate','baseline'):
                module=old if key=='baseline' else current
                start=time.perf_counter_ns()
                result=decode(module)
                elapsed=(time.perf_counter_ns()-start)/1e6
                assert result==expected
                if i>=0:
                    raw[key].append(elapsed)
        return dict(case=case,width=width,height=height,color=color,alpha=alpha,compressed_bytes=len(data),
                    output=list(expected[1:]),raw=raw,summary={key:quant(value) for key,value in raw.items()})
    finally:
        png.BoxSampler=current.BoxSampler


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline',type=Path)
    parser.add_argument('--case',choices=CASES,required=True)
    args=parser.parse_args()
    print(json.dumps(dict(python=sys.version,zlib=zlib.ZLIB_VERSION,samples=101,warmups=5,units='ms',
                          result=run(load(args.baseline),args.case)),indent=2))
