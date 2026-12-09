# SPDX-License-Identifier: MIT
"""Compare complete playlist snapshots on identical SQLite fixtures.
python -m apps.native.tests.benchmark_playlist_snapshot /tmp/music-core-baseline.py
"""
import importlib.util
import json
import math
import random
import sqlite3
import sys
import time
from apps.native import music_core as new

spec = importlib.util.spec_from_file_location('apps.native.music_core_baseline', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
rng = random.Random(717)
ids = [f'{i:032x}' for i in range(3000)]


def main():
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE tracks (id TEXT PRIMARY KEY)')
    conn.execute('CREATE TABLE playlists (id TEXT PRIMARY KEY,name TEXT UNIQUE,trackIds TEXT)')
    conn.executemany('INSERT INTO tracks VALUES (?)', [(i,) for i in ids[:1000]])
    a = old.MusicLibrary.__new__(old.MusicLibrary)
    b = new.MusicLibrary.__new__(new.MusicLibrary)
    a.db = b.db = conn
    def capture(f):
        try:
            return 'ok', f()
        except (ValueError,TypeError) as error:
            return type(error).__name__,str(error)
    for j in range(3500):
        conn.execute('DELETE FROM playlists')
        rows=[]
        for k in range(rng.randrange(0,15)):
            values=rng.sample(ids,rng.randrange(0,100))
            if j%3==0 and values:
                values[rng.randrange(len(values))]=rng.choice([None,1,[],{},'A'*32,'a'*31,'a'*33,'é'*32,values[0]])
            raw=json.dumps(values) if j%11 else rng.choice(['','{}','null','"abc"','['])
            rows.append((str(k),f'이름{k}',raw))
        conn.executemany('INSERT INTO playlists VALUES (?,?,?)',rows)
        assert capture(a.playlists)==capture(b.playlists), j
    print('parity',3500,flush=True)
    quant=lambda v:[round(sorted(v)[math.ceil(p*len(v))-1],3) for p in (.5,.95,.99)]
    for name,lists,count,universe in [('dense',100,1000,1000),('medium',30,300,1000),
                                     ('small',4,20,1000),('stale',100,1000,3000),('empty',0,0,1000)]:
        conn.execute('DELETE FROM playlists')
        conn.executemany('INSERT INTO playlists VALUES (?,?,?)',
                         [(str(i),f'목록{i}',json.dumps(rng.sample(ids[:universe],count))) for i in range(lists)])
        assert a.playlists()==b.playlists()
        def run(m):
            start=time.perf_counter_ns()
            m.playlists()
            return (time.perf_counter_ns()-start)/1e6
        for _ in range(5):
            run(a);run(b)
        x,y=[],[]
        for i in range(101):
            if i%2:
                y.append(run(b));x.append(run(a))
            else:
                x.append(run(a));y.append(run(b))
        print(name,quant(x),quant(y),flush=True)
    conn.close()


if __name__ == '__main__':
    main()
