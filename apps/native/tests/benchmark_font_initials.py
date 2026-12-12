"""Compare fixed revisions on a 4096-family catalog (no Qt required).

python3 -B -m apps.native.tests.benchmark_font_initials <baseline-ref>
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
    favorites = set(names[::17])
    queries = ['n', 'no', 'not', 'noto', 'noto s', 'noto sa', 'noto san',
               'noto sans', 'noto sans 0', 'noto sans 01']
    rng = random.Random(77)
    for _ in range(2000):
        query = rng.choice(queries + ['s noto', '한', '한글', 'cafe\u0301',
                                     'STRASSE', 'unlikely', 'source 01', '', ' '])
        only = bool(rng.randrange(2))
        assert baseline['filtered'](names, favorites, query, only) == filtered(names, favorites, query, only)
    for label, terms, only in (
            ('Latin typing', queries, False), ('favorites', queries, True),
            ('empty', [''], False),
            ('Hangul initials', ['ㄴ', 'ㄴㄴ', 'ㄴㄴㅅ', 'ㄴㄴㅅㅋ', 'ㄴㄴㅅㅋㅇ', 'ㅎㄱ'], False)):
        indexes = [baseline['FontSearchIndex'](names), FontSearchIndex(names)]
        if label == 'Hangul initials':
            indexes[0] = None  # baseline does not implement initials
        timings = [[], []]
        for trial in range(106):
            for side in ((0, 1) if trial % 2 == 0 else (1, 0)):
                start = time.perf_counter_ns()
                for query in terms:
                    if indexes[side] is None:
                        filtered(names, favorites, query, only)
                    else:
                        indexes[side].filter(favorites, query, only)
                if trial >= 5:
                    timings[side].append((time.perf_counter_ns() - start) / 1e6)
        print(label, 'ms/session (uncached reference for initials; baseline otherwise, candidate):',
              [(statistics.median(s), sorted(s)[math.ceil(.95 * len(s)) - 1]) for s in timings])


if __name__ == '__main__':
    main()
