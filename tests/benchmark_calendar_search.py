"""Real SQLite calendar search A/B, one scenario per invocation.
python -B tests/benchmark_calendar_search.py /tmp/calendar-old.py --case day
"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from apps.native import calendar_core as current


def load(path):
    spec=importlib.util.spec_from_file_location('apps.native._calendar_baseline',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def quant(values):
    ordered=sorted(values)
    return {f'p{int(q*100)}':ordered[math.ceil(q*len(values))-1] for q in (.5,.95,.99)}


def run(old, count, case, ascii_only):
    queries={'title':'alpha','day':'2026-12','body':'needle','multi':'alpha needle','missing':'not-found'}
    detail='short ASCII detail' if ascii_only else ('한글 e\u0301 Straße Ελληνικά 서울 Blender 설명  '*60)[:1900]
    titles=('Project alpha','Meeting beta') if ascii_only else ('프로젝트 alpha','회의 beta')
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'private/calendar.sqlite'
        a=old.CalendarStore(path)
        b=current.CalendarStore(path)
        try:
            rows=[]
            for i in range(count):
                day=f'2026-12-{i%28+1:02}'
                title=titles[0 if i%4==0 else 1]+f' {i}'
                rows.append((f'{i:032x}',1,day,title,i%2,'','',detail+(' needle' if i%10==0 else ''),day,'none',''))
            with a.transaction():
                a.db.executemany('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)',rows)
            q=queries[case]
            expected=a.search(q)
            raw={'baseline':[],'candidate':[]}
            for i in range(-5,101):
                for key in ('baseline','candidate') if i%2==0 else ('candidate','baseline'):
                    store=a if key=='baseline' else b
                    start=time.perf_counter_ns()
                    result=store.search(q)
                    elapsed=(time.perf_counter_ns()-start)/1e6
                    assert result==expected
                    if i>=0:
                        raw[key].append(elapsed)
            return dict(case=case,query=q,matches=len(expected),rows=count,ascii_only=ascii_only,raw=raw,
                        summary={key:quant(value) for key,value in raw.items()})
        finally:
            a.close()
            b.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline',type=Path)
    parser.add_argument('--rows',type=int,default=500)
    parser.add_argument('--case',choices=['title','day','body','multi','missing'],required=True)
    parser.add_argument('--ascii',action='store_true')
    args=parser.parse_args()
    if not 1<=args.rows<=current.MAX_EVENTS:
        parser.error('rows outside calendar limit')
    print(json.dumps(dict(python=sys.version,sqlite=sqlite3.sqlite_version,units='ms',samples=101,
        result=run(load(args.baseline.resolve()),args.rows,args.case,args.ascii)),indent=2))
