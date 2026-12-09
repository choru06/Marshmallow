# SPDX-License-Identifier: MIT
"""Compare actual History.view and Entry.summary without platform clipboard.
python -m apps.native.tests.benchmark_clipboard_ascii /tmp/clipboard-baseline.py
"""
import importlib.util
import math
from random import Random
import sys
from time import perf_counter_ns
from apps.native import clipboard_history as candidate

spec = importlib.util.spec_from_file_location('clipboard_baseline', sys.argv[1])
base = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = base
spec.loader.exec_module(base)


def main():
    rng = Random(3278)
    checked = 0
    vals = ['alpha BETA','Café','Cafe\u0301','한글','K','ſ','ß','Ａ','\0\t\n\x7f','😀','\u200d','\u00a0','abc xyz','a'*130+'한글']
    for _ in range(3000):
        a,b = base.History(lambda:0),candidate.History(lambda:0)
        for i in range(rng.randrange(1,20)):
            data = ''.join(rng.choices(vals,k=rng.randrange(1,10))).encode()
            kind = 'text' if i%9 else 'image'
            if kind == 'image':
                data = b'\x89PNG\r\n\x1a\n'+data
            for module,history in ((base,a),(candidate,b)):
                history.items.append(module.Entry(str(i),kind,data,b'',i%3==0))
        for query in [rng.choice(vals),rng.choice(vals)+' '+rng.choice(vals),'','\ud800']:
            for literal in (False,True):
                query = query[:128]
                kind = rng.choice(['all','text','image'])
                pin = rng.choice([False,True])
                hidden = rng.choice([False,False,True])
                assert a.view(query,kind,pin,literal,concealed=hidden)==b.view(query,kind,pin,literal,concealed=hidden)
                checked += 1
    for n in range(200):
        data = bytes(range(128))*3
        data = data[:n]+b'\xc3\xa9'+data[n:]
        assert base.Entry('1','text',data,b'').summary()==candidate.Entry('1','text',data,b'').summary()
        checked += 1
    print('parity',checked,flush=True)
    for mode,query,literal,length in [
        ('ascii missing','unmatched',False,32768),('ascii matched','alpha',False,32768),
        ('literal','alpha',True,32768),('ascii small','alpha',False,120),
        ('unicode','한글',False,32768),('browse','',False,32768),('concealed','alpha',False,32768)]:
        hs = []
        for module in (base,candidate):
            h = module.History(lambda:0)
            for i in range(40):
                data = (b'Alpha beta gamma\n'*3000 if mode!='unicode' else ('한글 Cafe\u0301 '*4000).encode())[:length]
                data = data.decode('utf8','ignore').encode()
                h.items.append(module.Entry(str(i),'text',data,b'',i%3==0))
            hs.append(h)
        reps = 5 if mode!='unicode' else 1
        def run(h):
            t = perf_counter_ns()
            for _ in range(reps):
                h.view(query,literal=literal,concealed=mode=='concealed')
            return (perf_counter_ns()-t)/1e6
        for _ in range(5):
            run(hs[0]);run(hs[1])
        x,y=[],[]
        for i in range(101):
            if i%2:
                y.append(run(hs[1]));x.append(run(hs[0]))
            else:
                x.append(run(hs[0]));y.append(run(hs[1]))
        q = lambda v:[round(sorted(v)[math.ceil(len(v)*k)-1],4) for k in (.5,.95,.99)]
        print(mode,reps,q(x),q(y),flush=True)


if __name__ == '__main__':
    main()
