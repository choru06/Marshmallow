#!/usr/bin/env python3
"""Compare complete MusicLibrary.rows implementations on one real SQLite database."""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import random
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from apps.native import music_core


def make_rows(fixture,n):
    rng=random.Random(816)
    artist='가수 Café Straße Σ 앨범 아티스트 '*8
    album='프로젝트 텍스처 Cafe\u0301 노래 모음 '*8
    prefix='/home/사용자/음악/프로젝트/앨범/작업/아티스트/렌더링/파일/'*8 if fixture=='longpaths' else '/music/'
    out=[]
    for i in range(n):
        if fixture=='unique':
            a,b=f'Artist {i}',f'Album {i}'
        elif fixture=='unique_unicode':
            a,b=artist+str(i),album+str(i)
        elif fixture=='ascii':
            a,b=f'Artist {i%20}',f'Album {i%50}'
        elif fixture=='ties':
            a,b='가수 Café','앨범'
        else:
            a,b=artist+str(i%20),album+str(i%50)
        title='Song' if fixture=='ties' else f'노래 {i}'
        out.append((f'{i:032x}',prefix+f'{i:04d}.mp3','stamp',title,a,b,i,b'cover' if i%3==0 else b''))
    rng.shuffle(out)
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',required=True,type=Path)
    args=parser.parse_args()
    spec=importlib.util.spec_from_file_location('apps.native._baseline_music_core',args.baseline)
    baseline=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    reports={}
    for fixture,n in [(name,1000) for name in ('ascii','unique','unique_unicode','longpaths','ties','repeated_unicode')]+[('ascii',32),('longpaths',32)]:
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'private'/'music.db'
            a=baseline.MusicLibrary(path)
            b=music_core.MusicLibrary(path)
            try:
                with a.transaction():
                    a.db.executemany('INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?)',make_rows(fixture,n))
                expected=a.rows()
                raw=[[],[]]
                for i in range(-4,101):
                    for j in ((0,1) if i%2==0 else (1,0)):
                        start=time.perf_counter_ns()
                        result=(a,b)[j].rows()
                        elapsed=(time.perf_counter_ns()-start)/1e6
                        assert result==expected
                        if i>=0:raw[j].append(elapsed)
                reports[fixture+'_'+str(n)]={'raw':raw,'summary':[
                    [sorted(v)[math.ceil(q*len(v))-1] for q in (.5,.95,.99)] for v in raw]}
            finally:
                a.close()
                b.close()
    print(json.dumps(dict(python=sys.version,sqlite=sqlite3.sqlite_version,samples=101,units='ms per rows()',results=reports),indent=2))


if __name__=='__main__':
    main()
