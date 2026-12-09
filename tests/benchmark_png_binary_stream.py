"""Benchmark the complete bounded PNG streaming path against a baseline sampler."""
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/native/tests')]
from apps.native import files_png_preview as png, files_png_box as candidate
from benchmark_png_binary_alpha import load
from test_png_binary_stream import fixture


def run(baseline):
    results = []
    original = png.BoxSampler
    try:
        for width, height, channels, mode in (
            (8192, 128, 4, 'binary'), (8192, 128, 4, 'blocks'),
            (4096, 128, 4, 'sparse'), (4096, 128, 4, 'fractional'),
            (8192, 128, 2, 'binary'),
        ):
            _, data = fixture(width, height, channels, mode)
            png.BoxSampler = baseline.BoxSampler
            expected = png.stream_png_preview(data, sampling='box')
            samples = [[], []]
            for i in range(9):
                for index in (0, 1) if i % 2 == 0 else (1, 0):
                    png.BoxSampler = (baseline, candidate)[index].BoxSampler
                    start = time.perf_counter_ns()
                    actual = png.stream_png_preview(data, sampling='box')
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    assert actual == expected
                    if i >= 2:
                        samples[index].append(elapsed)
            medians = [statistics.median(s) for s in samples]
            results.append(dict(width=width, height=height, channels=channels, mode=mode,
                                input_bytes=len(data), raw_ms=samples, median_ms=medians,
                                speedup=medians[0] / medians[1]))
    finally:
        png.BoxSampler = original
    return results


if __name__ == '__main__':
    print(json.dumps(dict(python=sys.version, pairs=7, results=run(load(sys.argv[1]))), indent=2))
