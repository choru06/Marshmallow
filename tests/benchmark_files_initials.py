#!/usr/bin/env python3
"""Compare two revision checkouts: python tests/benchmark_files_initials.py BASELINE CANDIDATE."""
import importlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time

CASES = {'mixed_selective':['ㄱㅅ rare'], 'mixed_missing':['ㄱㅅ missing'],
         'pure':['ㄱㅅ'], 'mixed_broad':['ㄱㅅ png'],
         'mixed_then_pure':['ㄱㅅ rare','ㄱㅅ','ㄱㅇㅇ','ㄱㅅ rare'],
         'literal_then_mixed':['rare','ㄱㅅ rare','ㄱㅅ rare 0']}


def child(root, name):
    sys.path.insert(0, str(Path(root).resolve()))
    from apps.native import files, files_tabs
    rows = []
    for i in range(5000):
        text = ('가슴_rare_' if i%100==0 else '고양이_렌더링_프로젝트_' if i%3 else 'ㄱㅅ_캐릭터_텍스처_')+str(i)+('.blend' if i%2 else '.png')
        rows.append(dict(name=text,path='/work/'+text,kind='directory' if i%97==0 else 'file',
                         size=i%19,modifiedMs=i,hidden=False,previewKind='blend' if text.endswith('.blend') else 'image'))
    rows.sort(key=lambda row:(row['kind']!='directory',*files._name_key(row['name'])))
    snapshot = dict(path='/work',parent='/',rows=rows,skipped=0,limited=False,nameOrdered=True)
    for line in sys.stdin:
        q = line.strip()
        if q == 'quit':
            break
        tab = files_tabs.BrowserTab()
        tab.commit(snapshot,'open')
        start = time.perf_counter_ns()
        for query in CASES[q]:
            tab.query = query
            result = tab.visible_rows('name')
        elapsed = (time.perf_counter_ns()-start)/1e6
        print(json.dumps([elapsed,result],ensure_ascii=False),flush=True)


def main():
    if len(sys.argv)==4 and sys.argv[1]=='--child':
        return child(*sys.argv[2:])
    if len(sys.argv)!=3:
        raise SystemExit(__doc__)
    roots = [Path(x).resolve() for x in sys.argv[1:]]
    revisions = [subprocess.check_output(['git','-C',str(p),'rev-parse','HEAD'],text=True).strip() for p in roots]
    processes = []
    try:
        for root in roots:
            processes.append(subprocess.Popen([sys.executable,'-B',__file__,'--child',str(root),'files'],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding='utf-8'))
        reports = {}
        for case in CASES:
            raw=[[],[]]; expected=None
            for i in range(-5,101):
                for j in ((0,1) if i%2==0 else (1,0)):
                    p=processes[j]
                    p.stdin.write(case+'\n'); p.stdin.flush()
                    elapsed,result=json.loads(p.stdout.readline())
                    if expected is None: expected=result
                    assert result==expected
                    if i>=0: raw[j].append(elapsed)
            reports[case]={'raw':raw,'summary':[[sorted(x)[math.ceil(q*len(x))-1] for q in (.5,.95,.99)] for x in raw]}
        print(json.dumps(dict(revisions=revisions,python=sys.version,samples=101,units='ms per query sequence',results=reports),indent=2))
    finally:
        for p in processes:
            if p.poll() is None:
                p.stdin.write('quit\n'); p.stdin.flush()
            p.wait(timeout=10)


if __name__=='__main__':
    main()
