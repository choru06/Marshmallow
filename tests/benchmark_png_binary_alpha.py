"""Paired strip-level A/B benchmark; no GUI or PNG decoding claims."""
import importlib.util
import json
from pathlib import Path
import random
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/native/tests')]
from apps.native import files_png_box as candidate
from test_png_box_binary import make_strip


def load(path):
    spec = importlib.util.spec_from_file_location('box_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(baseline):
    rng = random.Random(701)
    results = []
    for channels, bins, width, height, mode in (
        (4, 1024, 8, 8, 'binary'), (4, 1024, 8, 16, 'blocks'),
        (2, 1024, 8, 8, 'binary'), (4, 1024, 8, 8, 'sparse'),
        (4, 1024, 8, 8, 'fractional'), (4, 256, 2, 2, 'binary'),
    ):
        rows = make_strip(rng, bins, width, height, channels, mode)
        samplers = [m.BoxSampler(bins * width, height, bins, 1, channels, True)
                    for m in (baseline, candidate)]
        expected = samplers[0]._reduce(rows)
        assert samplers[1]._reduce(rows) == expected
        samples = [[], []]
        for i in range(9):
            for index in (0, 1) if i % 2 == 0 else (1, 0):
                start = time.perf_counter_ns()
                for _ in range(20):
                    actual = samplers[index]._reduce(rows)
                elapsed = (time.perf_counter_ns() - start) / 20e6
                assert actual == expected
                if i >= 2:
                    samples[index].append(elapsed)
        medians = [statistics.median(values) for values in samples]
        results.append(dict(channels=channels, bins=bins, width=width, height=height,
                            mode=mode, raw_ms=samples, median_ms=medians,
                            speedup=medians[0] / medians[1]))
    return results


if __name__ == '__main__':
    print(json.dumps(dict(python=sys.version, pairs=7, loops=20,
                          results=run(load(sys.argv[1]))), indent=2))
