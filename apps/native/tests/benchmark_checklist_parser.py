# SPDX-License-Identifier: MIT
"""Benchmark actual SQLite task views with baseline/current checklist parsers.
python -m apps.native.tests.benchmark_checklist_parser /tmp/task-store-baseline.py
"""
import importlib.util
import math
import random
import sqlite3
import sys
import time
from apps.native import task_store as new

spec = importlib.util.spec_from_file_location('apps.native.task_store_baseline', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)


def capture(f,v):
    try:
        return 'ok',f(v)
    except (ValueError,TypeError) as error:
        return type(error).__name__,str(error)


def main():
    rng=random.Random(717)
    checked=0
    for i in range(65536):
        c=chr(i)
        for v in ('- [x] '+c, '- [ ] a'+c+'b', c, '- ['+c+'] a'):
            assert capture(old.checklist_items,v)==capture(new.checklist_items,v),repr(v)
            checked+=1
    for _ in range(20000):
        v='\n'.join(rng.choice(['- [x] ','- [ ] ','- [X] ','','  ','- [ ]'])+
                    ''.join(rng.choices('abc한글 é\u2003\r\n\0\x85\t',k=rng.randrange(0,140)))
                    for _ in range(rng.randrange(0,35)))
        assert capture(old.checklist_items,v)==capture(new.checklist_items,v),repr(v)
        checked+=1
    for v in [None,1,[],{},b'x',' '*4097,'- [x] '+'a'*120,'- [x] '+'a'*121,'\n'*33]:
        assert capture(old.checklist_items,v)==capture(new.checklist_items,v)
        checked+=1
    print('parity',checked,flush=True)
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.execute(new.SCHEMA)
    a=old.TaskStore.__new__(old.TaskStore)
    b=new.TaskStore.__new__(new.TaskStore)
    a.db=b.db=db
    for label,n,lines in [('empty',2000,0),('small',2000,3),('dense',2000,32),('typical',100,8)]:
        db.execute('DELETE FROM tasks')
        db.executemany('INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?)',
                       [(str(i),1,'Task '+str(i),'Project '+str(i%8),'2026-12-09','description',
                         '\n'.join(f'- [{"x" if j%2 else " "}] 작업 {i} item {j}' for j in range(lines)),0)
                        for i in range(n)])
        assert a.view('2026-12-09','all')==b.view('2026-12-09','all')
        results=[[],[]]
        for i in range(106):
            for k in ([0,1] if i%2==0 else [1,0]):
                t=time.perf_counter_ns()
                (a,b)[k].view('2026-12-09','all')
                d=(time.perf_counter_ns()-t)/1e6
                if i>=5:
                    results[k].append(d)
        q=lambda v:[round(sorted(v)[math.ceil(len(v)*p)-1],3) for p in (.5,.95,.99)]
        print(label,n,lines,[q(v) for v in results],flush=True)
    db.close()


if __name__=='__main__':
    main()
