#!/usr/bin/env python3
"""Paired BrowserTab filter timings; compare separate checked-out worktrees."""
import argparse
import importlib.util
from pathlib import Path
import statistics
import sys
from time import perf_counter_ns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--candidate', required=True, type=Path)
    args = parser.parse_args()
    if args.baseline.resolve() == args.candidate.resolve():
        parser.error('select distinct worktrees')
    sys.path.insert(0, str(args.candidate.resolve()))
    from apps.native import files, files_tabs
    from apps.native.tests.test_files_empty_view_cache import fixture, snapshot
    name = 'apps.native.files_tabs_baseline'
    spec = importlib.util.spec_from_file_location(name, args.baseline / 'apps/native/files_tabs.py')
    baseline = importlib.util.module_from_spec(spec)
    sys.modules[name] = baseline
    spec.loader.exec_module(baseline)
    rows = fixture()
    for category in ('all', '3d'):
        for scenario in ('repeat', 'cold', 'first-term'):
            samples = [[], []]
            expected = files.filter_rows(rows, 'asset_001' if scenario == 'first-term' else '',
                                         False, category=category)
            for i in range(12):
                for j in ([0, 1] if i % 2 == 0 else [1, 0]):
                    cls = (baseline.BrowserTab, files_tabs.BrowserTab)[j]
                    times = []
                    if scenario == 'repeat':
                        tab = cls()
                        tab.commit(snapshot(rows), 'open')
                        tab.category = category
                        tab.visible_rows('name')
                    for _ in range(100):
                        if scenario != 'repeat':
                            tab = cls()
                            tab.commit(snapshot(rows), 'open')
                            tab.category = category
                            if scenario == 'first-term':
                                tab.visible_rows('name')
                                tab.query = 'asset_001'
                        start = perf_counter_ns()
                        actual = tab.visible_rows('name')
                        times.append(perf_counter_ns() - start)
                        if actual != expected:
                            raise AssertionError('ordered results differ')
                    samples[j].append(sum(times) / 1e6)
            print(category, scenario, [round(statistics.median(v), 4) for v in samples])


if __name__ == '__main__':
    main()
