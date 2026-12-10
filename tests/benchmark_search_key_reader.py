#!/usr/bin/env python3
"""Compare real ReaderStore page queries using baseline and candidate search_key."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.native import reader_core, notes_store

FIXTURES = {
    'hangul': '한국어 텍스처 렌더링 프로젝트 파일 이름과 설명입니다. ' * 250,
    'mixed': 'Blender 프로젝트 Cafe\u0301 배경 STRASSE Σ ' * 180,
    'ascii': 'the material render and lighting project ' * 180,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--fixture', choices=tuple(FIXTURES), required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('apps.native._baseline_notes_store', args.baseline)
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    functions = {'baseline': baseline.search_key, 'candidate': notes_store.search_key}
    raw = {key: [] for key in functions}
    with tempfile.TemporaryDirectory() as tmp:
        store = reader_core.ReaderStore(Path(tmp) / 'private' / 'reader.sqlite3')
        try:
            body = FIXTURES[args.fixture]
            with store.transaction():
                for i in range(2):
                    store.db.execute('INSERT INTO feeds VALUES(?,?,?)',
                                     (str(i),f'https://example.invalid/{i}','feed'))
                store.db.executemany('INSERT INTO articles VALUES(?,?,?,?,?,?,?,?,?)',
                    ((f'{i:064x}',str(i%2),'기사 '+str(i),'',
                      body+(' xyzneedle' if i%10==0 else ''),'',i//2,i%2,int(i%7==0))
                     for i in range(1000)))
            def run(key):
                fn = functions[key]
                store.db.create_function('search_key', 1, fn, deterministic=True)
                with patch.object(reader_core, 'search_key', fn):
                    start = time.perf_counter_ns()
                    page = store.article_page('', 'all', '기사 xyzneedle', True, False, 100)
                    return (time.perf_counter_ns()-start)/1e6, page
            expected = run('baseline')[1]
            for i in range(-4,101):
                for key in (list(functions) if i%2==0 else list(reversed(functions))):
                    elapsed, page = run(key)
                    assert page == expected
                    if i>=0:
                        raw[key].append(elapsed)
        finally:
            store.close()
    def percentiles(samples):
        values = sorted(samples)
        return {f'p{int(q*100)}':values[math.ceil(q*len(values))-1] for q in (.5,.95,.99)}
    print(json.dumps(dict(fixture=args.fixture, python=sys.version, sqlite=sqlite3.sqlite_version,
                          samples=101, units='ms per article_page', raw=raw,
                          summary={k:percentiles(v) for k,v in raw.items()}),indent=2))


if __name__ == '__main__':
    main()
