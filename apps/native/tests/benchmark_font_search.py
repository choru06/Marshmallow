"""Run from the repository root: python3 -B -m apps.native.tests.benchmark_font_search."""
import statistics
import time
import tracemalloc
from apps.native.font_catalog import FontSearchIndex, filtered


def main():
    labels = ["Noto Sans", "Noto Serif", "SUIT", "나눔스퀘어", "Café", "한글", "Inter", "Source Code"]
    names = [f"{labels[i % len(labels)]} {i:04d}" for i in range(4096)]
    favorites = set(names[::17])
    queries = ['n', 'no', 'not', 'noto', 'noto s', 'noto sans', '한', '한글',
               'cafe\u0301', 'unlikely', 'source 01']
    index = FontSearchIndex(names)
    for query in queries + ['', '  ']:
        for only in (False, True):
            assert filtered(names, favorites, query, only) == index.filter(favorites, query, only)
    for label, samples, only in [('typing', queries, False), ('favorites', queries, True), ('empty', [''], False)]:
        funcs = [lambda: [filtered(names, favorites, q, only) for q in samples],
                 lambda: [index.filter(favorites, q, only) for q in samples]]
        timings = [[], []]
        for i in range(31):
            for j in ((0, 1) if i % 2 == 0 else (1, 0)):
                start = time.perf_counter_ns()
                funcs[j]()
                timings[j].append((time.perf_counter_ns() - start) / 1e6 / len(samples))
        print(label, 'median ms/query (reference, indexed):', *map(statistics.median, timings))
    tracemalloc.start()
    cold = FontSearchIndex(names)
    cold.filter(favorites, 'unlikely', False)
    print('Retained index bytes (tracemalloc):', tracemalloc.get_traced_memory()[0])
    tracemalloc.stop()


if __name__ == '__main__':
    main()
