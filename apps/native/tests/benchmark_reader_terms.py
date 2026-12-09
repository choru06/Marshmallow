"""Run: python -m apps.native.tests.benchmark_reader_terms /tmp/baseline-reader.py"""
import importlib.util
import math
from pathlib import Path
from random import Random
import sys
import tempfile
from time import perf_counter_ns
from apps.native import reader_core as new

spec = importlib.util.spec_from_file_location('apps.native.baseline_reader_core', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
rng = Random(482)


def populate(d,count,large):
    with d.transaction():
        for i in range(32):
            d.db.execute('INSERT INTO feeds VALUES (?,?,?)',(str(i),f'https://example.com/{i}','feed'))
        for i in range(count):
            title=rng.choice(['Blender Café 한글','렌더링 Straße cafe\u0301','Alpha beta gamma','asset alpha','other','한글\0A'])
            body=rng.choice(['Blender Café 한글 alpha beta gamma','렌더링 STRASSE cafe\u0301','beta gamma other','alpha','nothing','한글\0A'])
            if large:
                body=(body+' '+('한글 cafe\u0301 Straße asset '*100))[:8192]
            d.db.execute('INSERT INTO articles VALUES (?,?,?,?,?,?,?,?,?)',
                (f'{i:064x}',str(i%32),title,'',body,'',i//2,i%2,int(i%7==0)))


def parity(a,b):
    n=0
    for feed in ('','1','999'):
        for mode in ('all','unread','starred'):
            for query in ('','  ','alpha','alpha beta','alpha beta gamma','café 한글','STRASSE 렌더링',
                          '한글\0A','한글 \0A','missing alpha','alpha alpha','cafe\u0301 한글'):
                for body in (False,True):
                    for oldest in (False,True):
                        args=feed,mode,query,body,oldest
                        assert a.articles(*args)==b.articles(*args); n+=1
                        assert a.matching_unread_ids(*args)==b.matching_unread_ids(*args); n+=1
                        for offset in (0,100,16000):
                            assert a.article_page(*args,offset)==b.article_page(*args,offset); n+=1
    print('parity',n,flush=True)


def benchmark(a,b):
    for query,body in [('alpha beta gamma',True),('café 한글 asset Straße',True),
                       ('missing alpha',True),('alpha beta gamma',False),('alpha',True)]:
        args=('', 'all', query, body, False, 100)
        assert a.article_page(*args)==b.article_page(*args)
        def run(module):
            start=perf_counter_ns()
            module.article_page(*args)
            return (perf_counter_ns()-start)/1e6
        for _ in range(3):
            run(a); run(b)
        vals=[[],[]]
        for i in range(21):
            for k in ((0,1) if i%2==0 else (1,0)):
                vals[k].append(run((a,b)[k]))
        quant=lambda xs:[round(sorted(xs)[math.ceil(len(xs)*q)-1],3) for q in (.5,.95,.99)]
        print(query,body,quant(vals[0]),quant(vals[1]),flush=True)


if __name__=='__main__':
    for count,large in [(500,False),(1000,True)]:
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'private'/'reader.db'
            a=old.ReaderStore(path)
            populate(a,count,large)
            b=new.ReaderStore(path)
            try:
                (benchmark if large else parity)(a,b)
            finally:
                a.close(); b.close()
