# SPDX-License-Identifier: MIT
"""Compare bounded ELF parsing on identical generated and real file fixtures.
python -m apps.compat.tests.benchmark_elf_names /tmp/binary-details-baseline.py
"""
import importlib.util
import io
import math
from pathlib import Path
import random
import tempfile
import time
import sys
from apps.compat import binary_details as candidate
from apps.compat.tests.test_binary_details import elf_many

spec = importlib.util.spec_from_file_location('baseline_binary_details', sys.argv[1])
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
rng = random.Random(61209)


def compare(data, size=None):
    size = len(data) if size is None else size
    for search in (False, True):
        assert base.elf_details(io.BytesIO(data), size, search_paths=search) == candidate.elf_details(
            io.BytesIO(data), size, search_paths=search)


def quant(v):
    return [round(sorted(v)[math.ceil(q * len(v))-1], 3) for q in (.5,.95,.99)]


def measure(run):
    for _ in range(5):
        run(base)
        run(candidate)
    x, y = [], []
    for i in range(101):
        if i % 2:
            y.append(run(candidate))
            x.append(run(base))
        else:
            x.append(run(base))
            y.append(run(candidate))
    return quant(x), quant(y)


def main():
    checks, fixtures = 0, []
    for n in (0,1,2,3,4,8,16,64,256,257):
        for bits in (32,64):
            for endian in ('<','>'):
                for gap in (0,10,512):
                    data=elf_many(n,bits,endian,gap)
                    compare(data)
                    checks += 2
                    fixtures.append(data)
    for i in range(4000):
        src=rng.choice(fixtures)
        data=bytearray(src)
        if i%5==0:
            data=data[:rng.randrange(len(data)+1)]
        else:
            for j in range(rng.randrange(1,5)):
                data[rng.randrange(len(data))]=rng.randrange(256)
        compare(data,len(src) if i%7==0 else len(data))
        checks += 2
    print('synthetic parity', checks, flush=True)
    files, seen = [], set()
    for folder in ('/usr/bin','/usr/lib/x86_64-linux-gnu'):
        if not Path(folder).is_dir():
            continue
        for f in sorted(Path(folder).iterdir()):
            try:
                st=f.stat()
                if not f.is_file() or (st.st_dev,st.st_ino) in seen:
                    continue
                with f.open('rb') as stream:
                    if stream.read(4) != b'\x7fELF':
                        continue
                    seen.add((st.st_dev,st.st_ino))
                    x=base.elf_details(stream,st.st_size,search_paths=True)
                with f.open('rb') as stream:
                    y=candidate.elf_details(stream,st.st_size,search_paths=True)
                assert x==y, str(f)
                if x['status']=='parsed':
                    files.append((f,st.st_size,len(x['libraries'])))
            except OSError:
                continue
    print('real ELF',len(seen),'parsed',len(files),flush=True)

    class Counting(io.BytesIO):
        def __init__(self,data):
            super().__init__(data)
            self.reads=self.bytes=0
        def read(self,n=-1):
            self.reads+=1
            self.bytes+=n
            return super().read(n)

    with tempfile.TemporaryDirectory() as tmp:
        for n,gap in ((2,0),(16,0),(64,0),(256,0),(64,512)):
            data=elf_many(n,gap=gap)
            counts=[]
            for module in (base,candidate):
                stream=Counting(data)
                assert module.elf_details(stream,len(data),search_paths=True)['status']=='parsed'
                counts.append((stream.reads,stream.bytes))
            print('reads',n,gap,counts)
            p=Path(tmp)/'elf'
            p.write_bytes(data)
            reps=100 if n<64 else 30
            def run(module):
                t=time.perf_counter_ns()
                for _ in range(reps):
                    with p.open('rb') as stream:
                        module.elf_details(stream,len(data),search_paths=True)
                return (time.perf_counter_ns()-t)/1e6
            print('fixture',n,gap,reps,measure(run),flush=True)
    real=sorted(files,key=lambda x:x[2],reverse=True)[:32]
    if real:
        print('real top',[(f.name,n) for f,_,n in real],flush=True)
        def run(module):
            t=time.perf_counter_ns()
            for p,size,n in real:
                with p.open('rb') as stream:
                    module.elf_details(stream,size,search_paths=True)
            return (time.perf_counter_ns()-t)/1e6
        print('real top32',measure(run),flush=True)


if __name__ == '__main__':
    main()
