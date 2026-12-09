#!/usr/bin/env python3
"""Interleaved baseline/current production Wi-Fi parsing and planning restore.

Run from a checkout: python -B tests/benchmark_network_planning.py --base REV
The selected baseline must be a trusted Git revision. Planning imports share
current store dependencies (unchanged by this PR). All writes use temporary
databases and generated data; no desktop services or user files are touched.
"""
import argparse
from contextlib import closing
import json
import math
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import tempfile
import time
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.native import planning_backup as current_backup


def load(path, revision=None, package=''):
    source = ((ROOT / path).read_bytes() if revision is None else
              subprocess.check_output(['git', 'show', revision + ':' + path], cwd=ROOT))
    module = types.ModuleType('benchmark_' + ('current' if revision is None else 'base'))
    module.__package__ = package
    module.__file__ = str(ROOT / path)
    exec(compile(source, module.__file__, 'exec'), module.__dict__)
    return module


def compare(old, new, samples, *, prepare=lambda: None, verify=lambda _: None):
    raw = [[], []]
    functions = (old, new)
    for index in range(-2, samples):
        for side in ((0, 1) if index % 2 == 0 else (1, 0)):
            prepare()
            start = time.perf_counter_ns()
            result = functions[side]()
            elapsed = (time.perf_counter_ns() - start) / 1_000_000
            verify(result)
            if index >= 0:
                raw[side].append(elapsed)
    def summary(values):
        ordered = sorted(values)
        return {f'p{p}_ms': ordered[math.ceil(len(ordered) * p / 100) - 1]
                for p in (50, 95, 99)}
    return {name: dict(summary(values), raw_ms=values)
            for name, values in zip(('base', 'current'), raw)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--samples', type=int, default=100)
    parser.add_argument('--rows', type=int, default=1000)
    args = parser.parse_args()
    if args.samples < 100 or not 1 <= args.rows <= 2000:
        parser.error('samples >= 100; rows in 1..2000')
    old_wifi = load('companion-shell/wifi_nearby.py', args.base)
    new_wifi = load('companion-shell/wifi_nearby.py')
    old_backup = load('apps/native/planning_backup.py', args.base, 'apps.native')
    raw_scan = '\n'.join(
        f'{"*" if i == 0 else ""}:Network-{i}:02\\:00\\:00\\:00\\:{i//256:02X}\\:{i%256:02X}:85:WPA2:5180 MHz'
        for i in range(args.rows))
    raw_profiles = '\n'.join(
        f'{i:08x}-1111-2222-3333-444444444444:802-11-wireless:Network-{i}'
        for i in range(args.rows))

    def wifi(module):
        return module.parse_scan(raw_scan), module.wifi_profiles(lambda *a, **kw: raw_profiles)

    expected = wifi(old_wifi)
    assert len(expected[0]) == len(expected[1]) == args.rows
    def check_wifi(result):
        assert result == expected
    report = dict(base=args.base, python=sys.version, platform=platform.platform(),
                  sqlite=sqlite3.sqlite_version, samples=args.samples, rows=args.rows,
                  wifi=compare(lambda: wifi(old_wifi), lambda: wifi(new_wifi),
                               args.samples, verify=check_wifi))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for kind in ('tasks', 'calendar'):
            factory = current_backup.STORES[kind]
            with closing(factory(root / kind / 'source' / 'private' / 'store.sqlite3')) as source:
                for i in range(args.rows):
                    if kind == 'tasks':
                        source.quick_add(f'Task {i}')
                    else:
                        source.save('', 0, '2026-12-09', f'Event {i}', True, '', '', '')
                path = root / (kind + '.jsonl')
                assert current_backup.export_backup(kind, source, path) == args.rows
                table = current_backup.TABLES[kind]
                sql = 'SELECT * FROM ' + table + ' ORDER BY id'
                expected_rows = list(map(tuple, source.db.execute(sql)))
                with closing(factory(root / kind / 'target' / 'private' / 'store.sqlite3')) as target:
                    def prepare():
                        with target.transaction():
                            target.db.execute('DELETE FROM ' + table)
                    def verify(result):
                        assert result == dict(added=args.rows, skipped=0)
                        assert list(map(tuple, target.db.execute(sql))) == expected_rows
                    report[kind + '_warm_restore'] = compare(
                        lambda: old_backup.restore_backup(kind, target, path),
                        lambda: current_backup.restore_backup(kind, target, path),
                        args.samples, prepare=prepare, verify=verify)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
