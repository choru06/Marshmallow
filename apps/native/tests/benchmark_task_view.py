"""Task view benchmark: python -m apps.native.tests.benchmark_task_view /tmp/task-baseline.py."""
import importlib.util
from pathlib import Path
import sqlite3
import statistics
import sys
import time
from apps.native import task_store as candidate


def main():
    if len(sys.argv)!=2:
        raise SystemExit('supply baseline task_store.py')
    spec=importlib.util.spec_from_file_location('apps.native._task_baseline',Path(sys.argv[1]))
    baseline=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    db=sqlite3.connect(':memory:')
    db.row_factory=sqlite3.Row
    db.execute(candidate.SCHEMA)
    rows=[]
    for i in range(2000):
        title=f'Blender 캐릭터 {i}' if i%3==0 else f'Render 작업 {i}'
        project=['3D 프로젝트','모델링','','Render'][i%4]
        planned=['','2026-12-09','2027-01-01'][i%3]
        body=('배경 재질 cafe\u0301 모션 alpha texture 한글 한 '*(40 if i%2 else 25))[:2000]
        checklist='\n'.join(f'- [{"x" if j%2 else " "}] 텍스처 {j}' for j in range(8))
        rows.append((str(i),1,title,project,planned,body,checklist,i%7==0))
    db.executemany('insert into tasks values (?,?,?,?,?,?,?,?)',rows)
    stores=[object.__new__(m.TaskStore) for m in (baseline,candidate)]
    for store in stores: store.db=db
    for query in ['blender','모델링','render 작업','blender 배경','재질 café','no match','']:
        assert stores[0].view('2026-12-09','all','',query)==stores[1].view('2026-12-09','all','',query)
        samples=[[],[]]
        for i in range(12):
            for k in ([0,1] if i%2==0 else [1,0]):
                start=time.perf_counter_ns()
                stores[k].view('2026-12-09','all','',query)
                if i: samples[k].append((time.perf_counter_ns()-start)/1e6)
        print(repr(query),samples,[statistics.median(x) for x in samples])
    db.close()


if __name__=='__main__':
    main()
