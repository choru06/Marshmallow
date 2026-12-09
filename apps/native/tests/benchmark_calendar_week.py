"""Run baseline CalendarStore.view and candidate on a shared SQLite fixture.
python -m apps.native.tests.benchmark_calendar_week /tmp/calendar-baseline.py
"""
import importlib.util
from datetime import date, timedelta
import math
from pathlib import Path
import random
import sqlite3
import sys
import time
from apps.native import calendar_core as candidate

spec = importlib.util.spec_from_file_location('apps.native.calendar_baseline', sys.argv[1])
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
rng = random.Random(20261209)


def row(i, start, end, kind):
    all_day = 1 if kind == 'none' and start != end else rng.randrange(2)
    return (f'{i:032x}', 1, start.isoformat(), f'일정 {rng.randrange(41)}', all_day,
            '' if all_day else '09:00', '' if all_day else '10:00', '',
            (end if kind == 'none' else start).isoformat(), kind,
            '' if kind == 'none' else end.isoformat())


def main():
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.execute(candidate.SCHEMA_V2)
    a = base.CalendarStore.__new__(base.CalendarStore)
    b = candidate.CalendarStore.__new__(candidate.CalendarStore)
    a.db = b.db = conn
    def fixture(rows):
        conn.execute('DELETE FROM events')
        conn.executemany('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)
    def compare(v, w):
        assert a.view(v, w) == b.view(v, w), (v, w)
    checked = 0
    for k in range(100):
        anchor = rng.choice([date(1900,1,1),date(2100,12,31),date(2024,2,29),
                             date(2026,12,1),date(2026,1,1),date(2026,12,31),date(2000,2,29)])
        rows = []
        for i in range(rng.choice([0,1,7,32,200,2000])):
            start = max(base.MIN_DATE,min(base.MAX_DATE,anchor+timedelta(days=rng.randrange(-400,20))))
            end = min(base.MAX_DATE,start+timedelta(days=rng.randrange(0,800)))
            rows.append(row(i,start,end,rng.choice(['none','daily','weekly','monthly'])))
        fixture(rows)
        for d in [-30,-7,-1,0,1,7,30]:
            v = max(base.MIN_DATE,min(base.MAX_DATE,anchor+timedelta(days=d))).isoformat()
            for w in [True,False]:
                compare(v,w)
                checked += 1
    print('parity', checked, flush=True)
    anchor = date(2026,12,7)
    for name in ['dense','weekly','monthly','mixed','sparse','small']:
        rows=[]
        for i in range(20 if name=='small' else 2000):
            if name=='dense':
                start=date(2025,1,1); end=date(2027,12,31); kind='daily'
            elif name=='weekly':
                start=date(2025,1,1)+timedelta(days=i%7); end=date(2027,12,31); kind='weekly'
            elif name=='monthly':
                start=date(2025,1,1)+timedelta(days=i%31); end=date(2027,12,31); kind='monthly'
            elif name=='sparse':
                start=anchor+timedelta(days=i%31); end=start; kind='none'
            else:
                start=anchor+timedelta(days=rng.randrange(-50,14))
                end=start+timedelta(days=rng.randrange(50))
                kind=rng.choice(['none','daily','weekly','monthly'])
            rows.append(row(i,start,end,kind))
        fixture(rows)
        compare('2026-12-09',True)
        def run(m):
            t=time.perf_counter_ns()
            m.view('2026-12-09',True)
            return (time.perf_counter_ns()-t)/1e6
        for i in range(5):
            run(a); run(b)
        x,y=[],[]
        for i in range(101):
            if i%2:
                y.append(run(b)); x.append(run(a))
            else:
                x.append(run(a)); y.append(run(b))
        q=lambda v:[round(sorted(v)[math.ceil(q*len(v))-1],3) for q in [.5,.95,.99]]
        out=b.view('2026-12-09',True)
        print(name,q(x),q(y),'agenda',len(out['events']),'counts',sum(d['count'] for d in out['days']),flush=True)
    conn.close()


if __name__ == '__main__':
    main()
