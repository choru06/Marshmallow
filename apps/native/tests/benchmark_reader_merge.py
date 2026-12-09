#!/usr/bin/env python3
"""Run the actual ReaderStore merge from two separate checkout roots."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

URL = 'https://example.com/feed'
BODY = '한글 Blender render scene ' * 170


def article(i, changed=False):
    return dict(key=str(i),title=f'Title {i}'+(' updated' if changed else ''),
                link=f'https://example.com/{i}',body=BODY+str(i)+('update' if changed else ''),
                published='2026-12-01')


def worker(root, scenario):
    sys.path.insert(0,str(root))
    from apps.native.reader_core import ReaderStore
    with tempfile.TemporaryDirectory() as temp:
        store=ReaderStore(Path(temp)/'private'/'reader.sqlite3')
        try:
            with patch('time.time_ns',return_value=10000):
                store.merge(URL,'Feed',[article(i) for i in range(500)])
            store.db.execute('UPDATE articles SET unread=0,starred=1 WHERE seen % 7=0')
            rows = ([article(i) for i in range(500,700)] if scenario=='new' else
                    [article(i,scenario=='allchanged' or scenario=='mixed' and i%2==0) for i in range(200)])
            before=store.db.total_changes
            with patch('time.time_ns',return_value=20000):
                start=time.perf_counter_ns()
                store.merge(URL,'Feed',rows,existing=True)
                elapsed=(time.perf_counter_ns()-start)/1e6
            snapshot=[list(map(tuple,store.db.execute('SELECT * FROM '+t+' ORDER BY id')))
                      for t in ('feeds','articles')]
            return dict(ms=elapsed,changes=store.db.total_changes-before,
                        digest=hashlib.sha256(json.dumps(snapshot).encode()).hexdigest())
        finally:
            store.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path)
    p.add_argument('--candidate',type=Path)
    p.add_argument('--worker',type=Path)
    p.add_argument('--scenario',choices=('same','mixed','allchanged','new'),default='same')
    p.add_argument('--runs',type=int,default=20)
    args=p.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker.resolve(),args.scenario)))
        return
    if not args.baseline or not args.candidate or not 2<=args.runs<=100:
        p.error('select two distinct checkout roots and 2–100 runs')
    roots=[args.baseline.resolve(),args.candidate.resolve()]
    if roots[0]==roots[1]:
        p.error('select distinct checkout roots')
    samples=[[],[]]; changes=[set(),set()]; digest=None
    for i in range(args.runs+1):
        for k in ([0,1] if i%2==0 else [1,0]):
            value=json.loads(subprocess.check_output([sys.executable,'-B',str(Path(__file__).resolve()),
                '--worker',str(roots[k]),'--scenario',args.scenario],text=True,timeout=30))
            if digest is None:
                digest=value['digest']
            if value['digest']!=digest:
                raise AssertionError('database contents differ')
            if i:
                samples[k].append(value['ms']);changes[k].add(value['changes'])
    for label,values,count in zip(('baseline','candidate'),samples,changes):
        print(label,'samples_ms=',values,'median_ms=',statistics.median(values),'row_changes=',sorted(count))


if __name__=='__main__':
    main()
