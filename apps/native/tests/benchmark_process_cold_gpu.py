#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Real sampler scheduling with controlled CPU/GPU I/O latency, not hardware timing."""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
from unittest.mock import patch


def worker(root, scan_delay, gpu_delay):
    sys.path.insert(0, str(root.resolve()))
    from apps.native import process_resources as resources

    def scan(**kwargs):
        time.sleep(scan_delay)
        return {'rows': []}

    def gpu(**kwargs):
        time.sleep(gpu_delay)
        return {'status': 'ok', 'devices': []}

    def values(cpu, **kwargs):
        return {'cpuPercent': cpu, 'gpu': kwargs['gpu_future'].result()}

    with patch.object(resources, '_read_snapshot', scan), \
         patch.object(resources, 'read_gpus', gpu), \
         patch.object(resources, 'read_cpu_rows', return_value={}), \
         patch.object(resources, 'combine_process_samples', return_value={'rows': []}), \
         patch.object(resources, 'cpu_usage', return_value=None), \
         patch.object(resources, 'cpu_core_usage', return_value=[]), \
         patch.object(resources, '_resource_values', values):
        start = time.perf_counter()
        value = resources.ProcessResourceSampler()(intel=True)
        elapsed = (time.perf_counter() - start) * 1000
    if value['resources']['gpu'] != {'status': 'ok', 'devices': []}:
        raise RuntimeError('changed GPU result')
    print(json.dumps(elapsed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--scan-delay', type=float, default=.05)
    parser.add_argument('--gpu-delay', type=float, default=.65)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.scan_delay, args.gpu_delay)
        return
    if not args.baseline or not args.candidate:
        parser.error('baseline and candidate roots required')
    variants = {'baseline': args.baseline, 'candidate': args.candidate}
    report = {}
    for scan, gpu in ((.05, .65), (.15, .8), (.25, .9)):
        samples = {name: [] for name in variants}
        for index in range(5):
            for name in (('baseline', 'candidate') if index % 2 == 0 else ('candidate', 'baseline')):
                result = subprocess.check_output([sys.executable, '-B', str(Path(__file__).resolve()),
                    '--worker', str(variants[name]), '--scan-delay', str(scan), '--gpu-delay', str(gpu)],
                    text=True, timeout=10)
                samples[name].append(json.loads(result))
        report[f'{scan}/{gpu}'] = {name: {'p50_ms': statistics.median(rows), 'samples': rows}
                                  for name, rows in samples.items()}
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
