"""A/B streaming transfer, excluding open/close, fsync and digest calculation."""
import argparse
import hashlib
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from pathlib import Path


def worker(root, src, dst, size):
    sys.path.insert(0, str(root.resolve()))
    from apps.native.files_copy import _copy_range
    with src.open('rb', buffering=0) as a, dst.open('wb', buffering=0) as b:
        tracemalloc.start()
        start = time.perf_counter_ns()
        done = _copy_range(a.fileno(), b.fileno(), 0, size, threading.Event(), None)
        elapsed = (time.perf_counter_ns()-start)/1e6
        peak = tracemalloc.get_traced_memory()[1]/1048576
        tracemalloc.stop()
    if done != size:
        raise ValueError('short copy')
    print(elapsed, peak)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--src', type=Path)
    parser.add_argument('--dst', type=Path)
    parser.add_argument('--size', type=int, default=32*1024*1024)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.src, args.dst, args.size)
        return
    if not args.baseline or not args.candidate:
        parser.error('baseline and candidate roots required')
    if not 2*1024*1024 <= args.size <= 256*1024*1024:
        parser.error('size must be 2–256 MiB')
    with tempfile.TemporaryDirectory() as temp:
        src, dst = Path(temp)/'src', Path(temp)/'dst'
        block = os.urandom(1024*1024)
        with src.open('wb') as f:
            remaining = args.size
            while remaining:
                data = block[:min(len(block),remaining)]
                f.write(data)
                remaining -= len(data)
        expected = digest(src)
        samples = [[], []]
        roots = [args.baseline, args.candidate]
        for i in range(13):
            for j in (i%2, 1-i%2):
                result = subprocess.check_output(
                    [sys.executable, '-B', str(Path(__file__).resolve()),
                     '--worker', str(roots[j]), '--src', str(src), '--dst', str(dst),
                     '--size', str(args.size)], text=True, timeout=30)
                if digest(dst) != expected:
                    raise ValueError('payload changed')
                if i:
                    samples[j].append(tuple(map(float, result.split())))
        print('median ms / peak MiB:', [(statistics.median(row[0] for row in values),
                                      statistics.median(row[1] for row in values)) for values in samples])


if __name__ == '__main__':
    main()
