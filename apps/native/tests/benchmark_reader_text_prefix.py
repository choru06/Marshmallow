"""Compare plain-text normalization from two source checkouts."""
import argparse
from pathlib import Path
import statistics
import subprocess
import sys
import time
import tracemalloc


def worker(root):
    sys.path.insert(0, str(root))
    from apps.native.reader_core import plain
    for label, value in (
            ('dense multiline', '한글  ABC\r\n' * 70000),
            ('dense single', 'x' * 900000),
            ('sparse', ' ' * 900000 + 'tail'),
            ('short', '한글 ABC\n' * 100)):
        samples = []
        for i in range(45):
            start = time.perf_counter_ns()
            result = plain(value, 8192)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            if i >= 5:
                samples.append(elapsed)
        tracemalloc.start()
        try:
            assert plain(value, 8192) == result
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        print(label, f'p50={statistics.median(samples):.4f}ms, peak={peak/1024:.1f}KiB')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('roots', nargs='+', type=Path)
    parser.add_argument('--worker', action='store_true')
    args = parser.parse_args()
    if args.worker:
        worker(args.roots[0].resolve())
    else:
        for root in args.roots:
            print(root, flush=True)
            subprocess.run([sys.executable, __file__, '--worker', str(root)], check=True)
