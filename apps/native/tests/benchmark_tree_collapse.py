"""Compare baseline and current tree view: python -m apps.native.tests.benchmark_tree_collapse /tmp/baseline-tree.py"""
import importlib.util
import math
from random import Random
import sys
from time import perf_counter_ns
from apps.native import process_tree as new

spec = importlib.util.spec_from_file_location('apps.native.baseline_tree', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
rng = Random(789)


def sample(n, kind):
    rows = []
    for i in range(1, n+1):
        parent = 0 if i == 1 else (1 if kind == 'star' else (i-1 if kind == 'chain'
            else ((i-2)//4+1 if kind == 'balanced' else rng.randrange(i))))
        rows.append(dict(pid=i, parentPid=parent,
                         name=rng.choice(['Blender','Ｃａｆｅ\u0301 render','프로세스','worker','Firefox','A'])+str(rng.randrange(100)),
                         rssBytes=rng.randrange(100), cpuPercent=rng.choice([None,0,1,10]),
                         state=rng.choice(['S','D','R'])))
    ids = {r['pid']:dict(uid=1000,startTicks=r['pid']) for r in rows}
    rng.shuffle(rows)
    return rows, ids


def main():
    tested = 0
    for j in range(500):
        n = rng.choice([0,1,50,127,128,129,256,512,513,1024,4096])
        kind = rng.choice(['star','chain','balanced','random'])
        rows, ids = sample(n,kind)
        if n and j%3 == 0:
            for r in rows[::17]:
                r['parentPid'] = rng.randrange(1,n+10)
                ids[r['pid']]['startTicks'] = 1
            for r in rows[::41]:
                ids.pop(r['pid'],None)
            rows += rows[::67]
        for order in ['name','cpu','memory','pid']:
            for query in ['', '  ', 'worker','pid:42','state:s']:
                limit = rng.choice([1,3,32,128,512])
                collapsed = set(rng.sample(range(1,n+1), min(n,rng.choice([0,1,5,50]))))
                args = rows,ids,query,order,limit
                assert old.tree_rows(*args,collapsed=collapsed) == new.tree_rows(*args,collapsed=collapsed)
                tested += 1
    print('parity', tested, flush=True)
    for kind, collapsed in [('star',{1}), ('balanced',{1}), ('balanced',{2,3,4}),
                            ('chain',{512}), ('random',{4096}), ('balanced',set())]:
        rows, ids = sample(4096,kind)
        for order in ('name','memory'):
            def run(module):
                start = perf_counter_ns()
                for _ in range(3):
                    module.tree_rows(rows,ids,'',order,512,collapsed=collapsed)
                return (perf_counter_ns()-start)/1e6
            assert old.tree_rows(rows,ids,'',order,512,collapsed=collapsed) == new.tree_rows(rows,ids,'',order,512,collapsed=collapsed)
            for _ in range(5):
                run(old); run(new)
            results = [[],[]]
            for i in range(101):
                for k in ((0,1) if i%2==0 else (1,0)):
                    results[k].append(run((old,new)[k]))
            qs = lambda x: [round(sorted(x)[math.ceil(q*len(x))-1],3) for q in (.5,.95,.99)]
            print(kind, collapsed, order, [qs(v) for v in results], flush=True)


if __name__ == '__main__':
    main()
