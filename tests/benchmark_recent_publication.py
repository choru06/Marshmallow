#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Alternate recent provider revisions on the same real temporary directory."""
import argparse
import importlib.util
import json
import random
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import quoteattr


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    args = parser.parse_args()
    variants = {name: load(getattr(args, name), name) for name in ('baseline', 'candidate')}
    report = {}
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        paths = [root / f'asset-{i:04d}.blend' for i in range(1000)]
        for path in paths:
            path.touch()
        random.Random(42).shuffle(paths)
        db = root / 'recently-used.xbel'
        db.write_text('<xbel>' + ''.join('<bookmark href=' + quoteattr(p.as_uri()) +
                      ' visited="2026-12-04T12:00:00Z"/>' for p in paths) + '</xbel>')
        expected = variants['baseline'].list_recent(db)
        key = expected[-1]['id']
        real = Path.lstat
        for label, operation in (
                ('list', lambda m: m.list_recent(db)),
                ('resolve20', lambda m: m.resolve(db, key, 'file')),
                ('search', lambda m: m.search_recent(db, 'asset'))):
            reference = operation(variants['baseline'])
            samples = {name: [] for name in variants}
            for index in range(21):
                for name in (('baseline', 'candidate') if index % 2 == 0 else ('candidate', 'baseline')):
                    start = time.perf_counter_ns()
                    actual = operation(variants[name])
                    samples[name].append((time.perf_counter_ns()-start)/1e6)
                    if actual != reference:
                        raise RuntimeError('changed result: ' + label)
            observations = {}
            for name, module in variants.items():
                seen = []
                def observe(path, *args, **kwargs):
                    seen.append(path)
                    return real(path, *args, **kwargs)
                with patch.object(Path, 'lstat', observe):
                    operation(module)
                observations[name] = {'p50_ms': statistics.median(samples[name]),
                                      'provider_lstat_calls': seen.count(db),
                                      'target_lstat_calls': len(seen)-seen.count(db)}
            report[label] = observations
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
