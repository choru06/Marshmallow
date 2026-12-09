#!/usr/bin/env python3
"""Real Qt A/B latency for worker completion, NOT app launch or frame presentation.

Run: python -m apps.native.tests.benchmark_future_delivery --samples 100
Uses the same directory, Qt event loop and worker work for both methods.
Cold means a new executor/worker per operation, not an OS cold-cache boot.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import platform
import tempfile
import time

from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, qVersion

from apps.native.future_delivery import FutureDelivery


def scan(folder):
    with os.scandir(folder) as rows:
        count = sum(row.is_file() for row in rows)
    return count, time.perf_counter_ns()


class Probe(QObject):
    def __init__(self, interval):
        super().__init__()
        self.loop = QEventLoop()
        self.timer = QTimer(self)
        self.timer.setInterval(interval)
        self.timer.timeout.connect(self.finish)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.loop.quit)
        self.delivery = FutureDelivery(self, self.finish)
        self.future = None
        self.result = None

    def finish(self):
        if self.future is None or not self.future.done():
            return
        self.timer.stop()
        count, completed = self.future.result()
        finished = time.perf_counter_ns()
        self.result = (count, completed, finished)
        self.loop.quit()

    def measure(self, pool, folder, method):
        self.result = None
        started = time.perf_counter_ns()
        self.future = pool.submit(scan, folder)
        if method == 'poll':
            self.timer.start()
        else:
            self.delivery.watch(self.future)
        self.timeout.start(5000)
        self.loop.exec()
        self.timeout.stop()
        self.timer.stop()
        if self.result is None or self.result[0] != 100:
            raise RuntimeError('worker completion timed out or returned incorrect data')
        _, completed, finished = self.result
        self.future = None
        return {'total_ms': (finished - started) / 1e6,
                'handoff_ms': (finished - completed) / 1e6}


def stats(values):
    ordered = sorted(values)
    return {f'p{p}': ordered[math.ceil(len(ordered) * p / 100) - 1]
            for p in (50, 95, 99)}


def benchmark(folder, interval, mode, samples):
    probe = Probe(interval)
    raw = {method: [] for method in ('poll', 'event')}
    warm = ThreadPoolExecutor(max_workers=1) if mode == 'warm_worker' else None
    try:
        if warm is not None:
            warm.submit(scan, folder).result(timeout=5)
        for i in range(samples):
            # Interleave opposite order to reduce drift and cache-order bias.
            for method in (('poll', 'event') if i % 2 == 0 else ('event', 'poll')):
                if warm is not None:
                    raw[method].append(probe.measure(warm, folder, method))
                else:
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        raw[method].append(probe.measure(pool, folder, method))
    finally:
        probe.delivery.close()
        if warm is not None:
            warm.shutdown()
    return {'interval_ms': interval, 'worker_mode': mode, 'samples_per_method': samples,
            'percentiles': {method: {key: stats([row[key] for row in rows])
                                      for key in ('total_ms', 'handoff_ms')}
                            for method, rows in raw.items()}, 'raw': raw}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=100)
    args = parser.parse_args()
    if args.samples < 100:
        parser.error('at least 100 samples per method are required for p99')
    app = QCoreApplication([])
    with tempfile.TemporaryDirectory() as folder:
        for i in range(100):
            (Path(folder) / str(i)).touch()
        results = [benchmark(folder, interval, mode, args.samples)
                   for interval in (30, 35, 50, 80)
                   for mode in ('cold_worker', 'warm_worker')]
    print(json.dumps({'scope': 'Qt worker submit to completion callback, no rendering',
                      'python': platform.python_version(), 'qt': qVersion(),
                      'platform': platform.platform(), 'cpu_count': os.cpu_count(),
                      'results': results}, indent=2))


if __name__ == '__main__':
    main()
