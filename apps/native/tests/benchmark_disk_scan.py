"""A/B full filesystem scan; run with baseline disk_scan.py as argv[1]."""
import importlib.util
import math
import os
from pathlib import Path
import random
import sys
import tempfile
import time


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    old = load(Path(sys.argv[1]), 'old')
    new = load(Path(__file__).resolve().parents[1] / 'disk_scan.py', 'new')
    rng = random.Random(614)
    names = ['.png','..png','...png','....PNG','.hidden.png','...','a.','a..png',
             '한글.블렌더','한글.BLEND','a.tar.gz','a.ＰＮＧ','a\udcff.png']
    for _ in range(50000):
        names.append(''.join(rng.choices('ab.한é\udcff_012', k=rng.randrange(1,20)))
                     + rng.choice(['','.png','.BLEND','.txt','.','..EXR']))
    for name in names:
        assert new.file_category(name) == old.SUFFIX_TYPE.get(Path(name).suffix.lower(),'other'), repr(name)
    print('suffix parity',len(names),flush=True)
    for n, flat in [(3000,True),(12000,False)]:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folders = [root] if flat else [root/f'folder-{i:02d}' for i in range(32)]
            for folder in folders:
                folder.mkdir(exist_ok=True)
            for i in range(n):
                suffix = rng.choice(['.blend','.EXR','.fbx','.png','.txt','.tar.gz',''])
                target = folders[i%len(folders)] / f'asset-{i:05d}{suffix}'
                with target.open('wb') as stream:
                    if i%11==0:
                        stream.truncate(i*1024)
                    else:
                        stream.write(b'x'*(i%8192))
            for name in ('.png','..PNG','한글.blend'):
                (root/name).write_bytes(b'x')
            (root/'link').symlink_to(folders[0])
            os.mkfifo(root/'pipe')
            src = next(x for x in folders[0].iterdir() if x.is_file() and not x.is_symlink())
            os.link(src,root/'hardlink')
            fd = os.open(os.fsencode(root)+b'/bad-\xff.PNG',os.O_CREAT|os.O_WRONLY,0o600)
            os.close(fd)
            for rank in (1,17,100):
                old.MAX_ROWS = new.MAX_ROWS = rank
                for budget in (1,257,100000):
                    old.MAX_ENTRIES = new.MAX_ENTRIES = budget
                    assert old.scan(root,clock=lambda:0)==new.scan(root,clock=lambda:0)
            old.MAX_ROWS = new.MAX_ROWS = 100
            old.MAX_ENTRIES = new.MAX_ENTRIES = 100000
            assert old.scan(root,clock=lambda:0)==new.scan(root,clock=lambda:0)
            assert old.scan('/'+str(root),clock=lambda:0)==new.scan('/'+str(root),clock=lambda:0)
            def run(module):
                start = time.perf_counter_ns()
                module.scan(root)
                return (time.perf_counter_ns()-start)/1e6
            for _ in range(5):
                run(old); run(new)
            vals = [[],[]]
            for i in range(101):
                for k in ((0,1) if i%2==0 else (1,0)):
                    vals[k].append(run((old,new)[k]))
            q = lambda xs: [round(sorted(xs)[math.ceil(len(xs)*v)-1],3) for v in (.5,.95,.99)]
            print(n,'flat',flat,'old',q(vals[0]),'new',q(vals[1]),flush=True)


if __name__ == '__main__':
    main()
