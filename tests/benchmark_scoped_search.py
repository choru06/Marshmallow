#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Alternating A/B of the real bounded folder-search helper; warm filesystem only."""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

NAMES = ['파일 관리자.blend', '시스템 파일.blend', '한글  문서.txt',
         'Cafe\u0301 모델.blend', 'ＦＯＯ.blend', 'foo.', 'foo..', 'foo..blend', 'foo',
         'ﬁle.blend', 'project ß.blend', '한글.txt', '①-모델.blend',
         'a\u00a0b.blend', 'model.txt']
QUERIES = ['missing', 'ㅅㅅ ㅍㅇ', 'assets 모델', 'ext:blend']


def load(root, label):
    modules = []
    for name in ('recent_files', 'favorite_folders'):
        spec = importlib.util.spec_from_file_location(
            name + '_' + label, root / 'companion-shell' / (name + '.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules.append(module)
    return modules


def scan(modules, root, query):
    previous = sys.modules.get('recent_files')
    sys.modules['recent_files'] = modules[0]
    try:
        return modules[1].search_folder(str(root), query)
    finally:
        if previous is None:
            del sys.modules['recent_files']
        else:
            sys.modules['recent_files'] = previous


def summary(samples):
    ordered = sorted(samples)
    return {'samples': samples, **{
        'p' + str(int(p * 100)): ordered[math.ceil(len(ordered) * p) - 1]
        for p in (.5, .95, .99)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path, required=True)
    parser.add_argument('--runs', type=int, default=101)
    args = parser.parse_args()
    if not 100 <= args.runs <= 1000:
        parser.error('runs 100–1000')
    variants = {name: load(getattr(args, name), name) for name in ('baseline', 'candidate')}
    results = {}
    with tempfile.TemporaryDirectory(prefix='mm-root-only-') as directory:
        root = Path(directory)
        for i in range(40):
            folder = root / f'Assets {i:02d}' / '프로젝트'
            folder.mkdir(parents=True)
            for j in range(96):
                (folder / (NAMES[j % len(NAMES)] + f' {j:03d}.blend')).touch()
        (root / '.hidden').mkdir()
        (root / '.hidden' / '파일.blend').touch()
        (root / 'link').symlink_to(root / 'Assets 00', target_is_directory=True)
        os.mkfifo(root / '파일-fifo')
        for query in QUERIES:
            expected = scan(variants['baseline'], root, query)
            assert expected == scan(variants['candidate'], root, query), query
            samples = {name: [] for name in variants}
            for index in range(args.runs):
                order = ('baseline', 'candidate') if index % 2 == 0 else ('candidate', 'baseline')
                for name in order:
                    start = time.perf_counter_ns()
                    actual = scan(variants[name], root, query)
                    samples[name].append((time.perf_counter_ns() - start) / 1e6)
                    if actual != expected:
                        raise RuntimeError('search output changed: ' + query)
            results[query] = {name: summary(values) for name, values in samples.items()}
    print(json.dumps({'scope': 'warm-filesystem helper calls, 3840 files plus folders',
                      'python': sys.version, 'runs': args.runs, 'results': results},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
