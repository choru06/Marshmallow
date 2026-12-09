"""Compare the existing font index to a baseline checkout without changing it.

python3 -B -m apps.native.tests.benchmark_font_narrowing <baseline-ref>
"""
import math
import random
import statistics
import subprocess
import sys
import time
from apps.native.font_catalog import FontSearchIndex, filtered

def main():
    if len(sys.argv) != 2:
        raise SystemExit("Pass the baseline git ref")
    source = subprocess.check_output(
        ["git", "show", sys.argv[1] + ":apps/native/font_catalog.py"], text=True)
    baseline = {"__name__": "apps.native.font_catalog_baseline", "__package__": "apps.native"}
    exec(compile(source, "<baseline>", "exec"), baseline)
    labels = ['Noto Sans', 'Noto Serif', 'SUIT', '나눔스퀘어', 'Café', '한글',
              'Inter', 'Source Code', 'Straße', 'Other']
    names = [f'{labels[i % len(labels)]} {i:04d}' for i in range(4096)]
    indexes = [baseline["FontSearchIndex"](names), FontSearchIndex(names)]
    queries = ['n', 'no', 'not', 'noto', 'noto s', 'noto sa', 'noto san',
               'noto sans', 'noto sans 0', 'noto sans 01']
    rng = random.Random(77)
    for _ in range(1000):
        query = rng.choice(queries + ['s noto', '한', '한글', 'cafe\u0301',
                                     'STRASSE', 'unlikely', 'source 01', '', ' '])
        favorites = set(rng.sample(names, 20))
        only = bool(rng.randrange(2))
        expected = filtered(names, favorites, query, only)
        for index in indexes:
            assert index.filter(favorites, query, only) == expected
    timings = [[], []]
    favorites = set(names[::17])
    for trial in range(106):
        for side in ((0, 1) if trial % 2 == 0 else (1, 0)):
            start = time.perf_counter_ns()
            for query in queries:
                indexes[side].filter(favorites, query, False)
            if trial >= 5:
                timings[side].append((time.perf_counter_ns() - start) / 1e6)
    for label, samples in zip(("baseline", "candidate"), timings):
        ordered = sorted(samples)
        print(label, "p50/p95/p99 ms per 10-query session:",
              statistics.median(ordered), ordered[math.ceil(.95 * len(ordered)) - 1],
              ordered[math.ceil(.99 * len(ordered)) - 1])

if __name__ == "__main__":
    main()
