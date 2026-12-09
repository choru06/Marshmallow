# SPDX-License-Identifier: MIT
"""Compare DRM parsers with actual fdinfo-shaped fixtures and file reads.
python -m apps.native.tests.benchmark_drm_parser /tmp/process-drm-baseline.py
"""
import importlib.util
import math
from pathlib import Path
import random
import sys
import tempfile
import time
from apps.native import process_drm as b

spec = importlib.util.spec_from_file_location('apps.native.process_drm_baseline', sys.argv[1])
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)
r = random.Random(717)
ORDINARY = 'pos: 0\nflags: 02000002\nmnt_id: 1\nino: 2\n'


def fixture(n, client=42):
    return ORDINARY + f'drm-driver: amdgpu\ndrm-pdev: 0000:03:00.0\ndrm-client-id: {client}\n' + ''.join(
        f'drm-engine-render{i}: {1234+i} ns\ndrm-engine-capacity-render{i}: 2\n'
        f'drm-cycles-render{i}: 500\ndrm-total-cycles-render{i}: 1000\n'
        f'drm-resident-region{i}: 100 KiB\ndrm-memory-region{i}: 1 MiB\n' for i in range(n))


def measure(run):
    for _ in range(5):
        run(a); run(b)
    x,y=[],[]
    for i in range(101):
        if i%2:
            y.append(run(b));x.append(run(a))
        else:
            x.append(run(a));y.append(run(b))
    q=lambda v:[round(sorted(v)[math.ceil(len(v)*k)-1],4) for k in (.5,.95,.99)]
    return q(x),q(y)


def main():
    checked=0
    for i in range(65536):
        for key in ('_uint','_bytes'):
            for text in (chr(i),'1'+chr(i)+'2','123'+chr(i)+'KiB'):
                assert getattr(a,key)(text)==getattr(b,key)(text)
                checked+=1
    vals=['','0','00','1','18446744073709551615','18446744073709551616','9007199254740991','9007199254740992',
          '0'*20,'0'*21,'１２','١','2 KiB','3 MiB','3\u2003ns','5 ns','-1','+1','1.0','1 kB','999999999999999999999']
    for i in range(10000):
        head='pos: 0\nflags: 02000002\n'+'drm-driver: '+r.choice(['i915','xe','amdgpu','bad'])+'\ndrm-pdev: '+r.choice(['0000:03:00.0','00000000:AF:1f.7','bad'])+'\ndrm-client-id: '+r.choice(vals)+'\n'
        lines=[f'drm-{r.choice(["engine","engine-capacity","cycles","total-cycles","resident","memory","unknown"])}-{r.choice(["render","copy","vram","a_1","bad!","x"*33])}: {r.choice(vals)}' for _ in range(r.randrange(50))]
        if i%4==0:head='drm-driver: amdgpu\ndrm-pdev: 0000:03:00.0\ndrm-client-id: 10\n'
        text=head+'\n'.join(lines)
        assert a.parse_fdinfo(text)==b.parse_fdinfo(text)
        checked+=1
    print('parity',checked,flush=True)
    for label,text,reps in [('ordinary',ORDINARY,300),('1 engine',fixture(1),100),
                            ('8 engines',fixture(8),100),('32 engines',fixture(32),30)]:
        def run(m):
            start=time.perf_counter_ns()
            for _ in range(reps):
                m.parse_fdinfo(text)
            return (time.perf_counter_ns()-start)/1e6
        print(label,reps,measure(run),flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        paths=[]
        for i in range(256):
            p=Path(tmp)/str(i)
            p.write_text(fixture(8,i) if i%8==0 else ORDINARY)
            paths.append(p)
        assert [a.parse_fdinfo(p.read_text()) for p in paths]==[b.parse_fdinfo(p.read_text()) for p in paths]
        def run(m):
            start=time.perf_counter_ns()
            for p in paths:
                m.parse_fdinfo(p.read_text())
            return (time.perf_counter_ns()-start)/1e6
        print('256 files (32 DRM)',measure(run),flush=True)


if __name__=='__main__':
    main()
