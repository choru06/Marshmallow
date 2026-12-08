# SPDX-License-Identifier: MIT
"""Compare CAM16/HCT kernels and unchanged production palette scoring.
python tests/benchmark_cam16_hct.py /tmp/baseline-cam16-hct.py
"""
import colorsys
from collections import Counter
import importlib.util
import math
from pathlib import Path
import random
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1] / 'companion-shell'


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_palette(module):
    # Execute the same pure functions in session_extras without loading
    # desktop/portal dependencies. This benchmark excludes image decoding.
    source = (ROOT / 'session_extras.py').read_text()
    code = source[source.index('def relative_luminance'):source.index('def _palette_stamp')]
    env = dict(math=math, colorsys=colorsys, Counter=Counter,
               hct_from_rgb=module.hct_from_rgb, solve_hct=module.solve_hct)
    exec(code, env)
    return env['palette_from_pixels']


def exact(a, b):
    if isinstance(a, tuple):
        return len(a) == len(b) and all(exact(x, y) for x, y in zip(a, b))
    if isinstance(a, float):
        return struct.pack('d', a) == struct.pack('d', b)
    return a == b


def main():
    old = load(Path(sys.argv[1]), 'baseline_hct')
    new = load(ROOT / 'cam16_hct.py', 'current_hct')
    a, b = load_palette(old), load_palette(new)
    rng = random.Random(320)
    n = 0
    for i in range(30000):
        rgb = (tuple(rng.randrange(256) for _ in range(3)) if i%2
               else tuple(rng.uniform(-20, 300) for _ in range(3)))
        assert exact(old.hct_from_rgb(rgb), new.hct_from_rgb(rgb))
        n += 1
    for _ in range(2000):
        v = (rng.uniform(-720, 720), rng.uniform(-10, 170), rng.uniform(-5, 105))
        assert old.solve_hct(*v) == new.solve_hct(*v)
        n += 1
        j, ch, hue = rng.uniform(.001, 100), rng.uniform(0, 150), rng.uniform(-360, 360)
        assert exact(old.xyz_from_jch(j, ch, hue), new.xyz_from_jch(j, ch, hue))
        n += 1
    for _ in range(250):
        data = [tuple(rng.randrange(256) for _ in range(3)) + (rng.randrange(160, 256),)
                for _ in range(rng.randrange(1, 257))]
        assert a(data) == b(data)
        n += 1
    print('parity', n, flush=True)
    workloads = {
        'photo_like_4096': [tuple(rng.randrange(256) for _ in range(3)) + (255,) for _ in range(4096)],
        'gradient_4096': [(r*4, g*4, ((r+g)*2)%256, 255) for r in range(64) for g in range(64)],
        'repeated_4096': [(r*32, g*32, (r+g)*16, 255) for r in range(8) for g in range(8)]*64,
    }
    for name, data in workloads.items():
        assert a(data) == b(data)
        def run(f):
            t = time.perf_counter_ns()
            f(data)
            return (time.perf_counter_ns() - t)/1e6
        for _ in range(5):
            run(a); run(b)
        x, y = [], []
        for i in range(101):
            if i%2:
                y.append(run(b)); x.append(run(a))
            else:
                x.append(run(a)); y.append(run(b))
        quant = lambda v: [round(sorted(v)[math.ceil(len(v)*q)-1], 3) for q in (.5,.95,.99)]
        print(name, quant(x), quant(y), flush=True)


if __name__ == '__main__':
    main()
