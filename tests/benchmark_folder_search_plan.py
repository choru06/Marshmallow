"""Compare folder-search ranking on two checkouts (no user data)."""
import argparse
import importlib.util
import json
import math
import sys
import tempfile
import time
from pathlib import Path


def load(checkout, name):
    shell = checkout / 'companion-shell'
    def module(key, path):
        spec = importlib.util.spec_from_file_location(key, path)
        value = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(value)
        return value
    recent = module('recent_files', shell / 'recent_files.py')
    favorite = module(name, shell / 'favorite_folders.py')
    def search(root, query):
        previous = sys.modules.get('recent_files')
        sys.modules['recent_files'] = recent
        try:
            return favorite.search_folder(str(root), query)
        finally:
            if previous is None:
                sys.modules.pop('recent_files', None)
            else:
                sys.modules['recent_files'] = previous
    return search


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--samples', type=int, default=101)
    parser.add_argument('--query', default='ㅅㅅ ㅍㅇ')
    args = parser.parse_args()
    if args.samples < 1:
        parser.error('samples must be positive')
    searches = [load(args.baseline, 'favorite_base'), load(args.candidate, 'favorite_new')]
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for i in range(40):
            folder = root / f'Assets {i:02d}' / '시스템'
            folder.mkdir(parents=True)
            for j in range(96):
                (folder / f'시스템 파일 {j:03d}.blend').touch()
        expected = searches[0](root, args.query)
        assert searches[1](root, args.query) == expected
        samples = [[], []]
        for i in range(args.samples):
            for index in (i % 2, 1 - i % 2):
                start = time.perf_counter_ns()
                result = searches[index](root, args.query)
                elapsed = (time.perf_counter_ns() - start) / 1e6
                assert result == expected
                samples[index].append(elapsed)
        def summary(values):
            ordered = sorted(values)
            return {f'p{p}': ordered[math.ceil(p / 100 * len(values)) - 1]
                    for p in (50, 95, 99)} | {'samples_ms': values}
        print(json.dumps({'query': args.query, 'baseline': summary(samples[0]),
                          'candidate': summary(samples[1])}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
