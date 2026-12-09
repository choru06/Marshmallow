"""A/B existing preview projection. python -m apps.native.tests.benchmark_board_add /tmp/baseline-board.py"""
import importlib.util
import math
from pathlib import Path
from random import Random
import sys
import tempfile
from time import perf_counter_ns
from apps.native import board_core as new

spec = importlib.util.spec_from_file_location('apps.native.baseline_board_core', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
BOARD = 'a'*32


def fill(store, count, preview, rng):
    with store.transaction():
        store.db.execute('INSERT INTO boards VALUES (?,?)', (BOARD,'board'))
        for i in range(count):
            x,y = rng.choice([(32+(i%14)*264,32+(i//14)*264),(55,66),(32,32)])
            store.db.execute('INSERT INTO cards VALUES (?,?,1,?,?,?,?,?,?)',
                             (f'{i:032x}',BOARD,'old','',x,y,240,preview))


def parity():
    rng = Random(400)
    for i in range(500):
        n = rng.randrange(65)
        preview = rng.choice([b'x',b'',b'x'*(new.MAX_PREVIEW+1),'abc\0tail',42,2.5])
        rows = [('asset'+str(j),b'new') for j in range(rng.randrange(17))]
        if i%7==0:
            rows.append(('bad',b''))
        if i%11==0:
            rows.append(('\0bad',b'ok'))
        results = []
        with tempfile.TemporaryDirectory() as tmp:
            for k,module in enumerate((old,new)):
                store = module.BoardStore(Path(tmp)/str(k)/'boards.sqlite3')
                try:
                    fill(store,n,preview,Random(i))
                    try:
                        store.add(BOARD,rows)
                        status = 'ok'
                    except Exception as error:
                        status = type(error).__name__,str(error)
                    records = store.db.execute(
                        'SELECT name,groupName,x,y,size,preview FROM cards WHERE board=? ORDER BY rowid',
                        (BOARD,)).fetchall()
                    results.append((status,[tuple(r) for r in records]))
                finally:
                    store.close()
        assert results[0]==results[1], (i,n,results[0][0],results[1][0])
    print('parity 500 SQLite state/error cases',flush=True)


def benchmark():
    for count,size,batch in [(0,0,16),(48,128*1024,1),(48,128*1024,16)]:
        with tempfile.TemporaryDirectory() as tmp:
            stores = [m.BoardStore(Path(tmp)/str(i)/'boards.sqlite3') for i,m in enumerate((old,new))]
            try:
                for store in stores:
                    fill(store,count,b'x'*size,Random(12))
                rows = [(f'new-{i}',b'y'*1024) for i in range(batch)]
                def run(store):
                    start = perf_counter_ns()
                    store.add(BOARD,rows)
                    elapsed = (perf_counter_ns()-start)/1e6
                    # Reset outside the timed region, preserving the old cards.
                    store.db.execute('DELETE FROM cards WHERE rowid>?',(count,))
                    return elapsed
                for _ in range(5):
                    run(stores[0]); run(stores[1])
                vals=[[],[]]
                for i in range(101):
                    for k in ((0,1) if i%2==0 else (1,0)):
                        vals[k].append(run(stores[k]))
                q=lambda xs:[round(sorted(xs)[math.ceil(len(xs)*v)-1],3) for v in (.5,.95,.99)]
                print(count,size,batch,q(vals[0]),q(vals[1]),flush=True)
            finally:
                for store in stores:
                    store.close()


if __name__=='__main__':
    parity()
    benchmark()
