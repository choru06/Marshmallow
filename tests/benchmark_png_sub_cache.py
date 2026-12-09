"""Compare complete PNG stream decoding; baseline module supplied as argv[1]."""
import importlib.util
import json
from pathlib import Path
import random
import statistics
import struct
import sys
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from apps.native import files_png_preview as candidate


def fixture(width,height,channels,pattern):
    rng = random.Random(813)
    def row():
        return rng.randbytes(width*channels)
    if pattern == 'large-bands':
        a,b = (rng.randbytes(256)*(width*channels//256) for _ in range(2))
    else:
        a,b = row(),row()
    compressor = zlib.compressobj(1)
    parts = []
    for y in range(height):
        residual = (a if pattern == 'repeat' else (a,b)[y//8%2]
                    if pattern in ('bands','large-bands') else row())
        parts.append(compressor.compress(b'\1'+residual))
    parts.append(compressor.flush())
    header = struct.pack('>IIBBBBB',width,height,8,{1:0,2:4,3:2,4:6}[channels],0,0,0)
    return (candidate.SIGNATURE+candidate._chunk(b'IHDR',header)
            + candidate._chunk(b'IDAT',b''.join(parts))+candidate._chunk(b'IEND',b''))


def run(baseline):
    for width,height,channels,pattern in ((8192,256,4,'repeat'),(8192,256,4,'bands'),
                                         (8192,128,4,'unique'),(257,256,3,'unique')):
        data = fixture(width,height,channels,pattern)
        expected = baseline.stream_png_preview(data)
        samples = [[],[]]
        for i in range(7):
            for j in (0,1) if i%2==0 else (1,0):
                start = time.perf_counter_ns()
                actual = (baseline,candidate)[j].stream_png_preview(data)
                elapsed = (time.perf_counter_ns()-start)/1e6
                assert actual == expected
                if i>=2:
                    samples[j].append(elapsed)
        medians = [statistics.median(s) for s in samples]
        print(json.dumps(dict(width=width,height=height,channels=channels,pattern=pattern,
                              medians_ms=medians,speedup=medians[0]/medians[1],raw_ms=samples)))


def run_large(baseline):
    # 18,874,368 pixels: above the production 4096*4096 streaming cutoff.
    data = fixture(8192,2304,4,'large-bands')
    for mode in ('nearest','box'):
        expected = baseline.stream_png_preview(data,sampling=mode)
        samples = [[],[]]
        for i in range(4):
            for j in (0,1) if i%2==0 else (1,0):
                start = time.perf_counter_ns()
                actual = (baseline,candidate)[j].stream_png_preview(data,sampling=mode)
                elapsed = (time.perf_counter_ns()-start)/1e6
                assert actual == expected
                if i:
                    samples[j].append(elapsed)
        medians = [statistics.median(s) for s in samples]
        print(json.dumps(dict(width=8192,height=2304,channels=4,mode=mode,
                              input_bytes=len(data),medians_ms=medians,
                              speedup=medians[0]/medians[1],raw_ms=samples)))


if __name__ == '__main__':
    spec = importlib.util.spec_from_file_location('apps.native.png_baseline',sys.argv[1])
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    (run_large if "--large" in sys.argv[2:] else run)(baseline)
