# SPDX-License-Identifier: MIT
"""Compare the production ZIP extraction planner on shared ZipInfo snapshots.
python -m apps.native.tests.benchmark_zip_plan /tmp/archive-zip-baseline.py
"""
import importlib.util
import io
import math
from pathlib import Path
import random
import stat
import sys
import time
import unicodedata
from unittest.mock import patch
import zipfile
from apps.native import archive_zip as new

spec = importlib.util.spec_from_file_location('apps.native.archive_zip_baseline', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)


class Archive:
    def __init__(self, infos):
        self.infos = infos

    def infolist(self):
        return self.infos


def fixture(names):
    rows = []
    for name in names:
        z = zipfile.ZipInfo(name)
        z.file_size = z.compress_size = 0 if z.is_dir() else 5
        rows.append(z)
    return Archive(rows)


def capture(module, archive, count):
    try:
        return 'ok', module._extract_plan(archive, count)
    except (ValueError, UnicodeError) as error:
        return type(error).__name__, str(error)


def main():
    rng = random.Random(717)
    parts = ['렌더', 'Cafe\u0301', 'Café', 'A', 'a', 'ß', 'SS', 'aa', '작업',
             'scene.blend', '..', '.', '', ' x', 'x ', 'a\\b', 'a:b', '\x00',
             '\u200f', 'a'*256, 'a'*255]
    for j in range(12000):
        names = ['/'.join(rng.choices(parts, k=rng.randrange(1,7))) +
                 ('/' if rng.randrange(4)==0 else '') for _ in range(rng.randrange(0,15))]
        arc = fixture([x or 'empty' for x in names])
        if arc.infos and j%11==0:
            arc.infos[0].flag_bits |= 1
        if arc.infos and j%13==0:
            arc.infos[-1].external_attr = (stat.S_IFLNK|0o777)<<16
            arc.infos[-1].create_system = 3
        if arc.infos and j%17==0:
            arc.infos[0].compress_type = 99
        count = len(arc.infos) + (j%19==0)
        assert capture(old,arc,count) == capture(new,arc,count), names
    print('parity', 12000, flush=True)
    q = lambda v: [round(sorted(v)[math.ceil(p*len(v))-1],3) for p in (.5,.95,.99)]
    for name, paths in [
        ('deep',[f'프로젝트/텍스처/Cafe\u0301/캐릭터/재질/맵/작업/asset/render/version/shot/textures/{i}.png' for i in range(4000)]),
        ('wide',[f'{i}.png' for i in range(4000)]),
        ('mixed',[f'작업/{i%40}/렌더/{i}.png' for i in range(4000)]),
        ('shallow',[f'작업/{i}.png' for i in range(4000)]),
        ('small',[f'작업/{i}.png' for i in range(20)])]:
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as archive:
            for p in paths:
                archive.writestr(p,b'x')
        with zipfile.ZipFile(buf) as arc:
            assert old._extract_plan(arc,len(paths)) == new._extract_plan(arc,len(paths))
            counts=[]
            for module in (old,new):
                with patch.object(unicodedata,'normalize',wraps=unicodedata.normalize) as normalize:
                    module._extract_plan(arc,len(paths))
                    counts.append(normalize.call_count)
            def run(module):
                t=time.perf_counter_ns()
                module._extract_plan(arc,len(paths))
                return (time.perf_counter_ns()-t)/1e6
            for _ in range(5):
                run(old); run(new)
            x,y=[],[]
            for i in range(101):
                if i%2:
                    y.append(run(new)); x.append(run(old))
                else:
                    x.append(run(old)); y.append(run(new))
            print(name,len(paths),q(x),q(y),'normalize',counts,flush=True)


if __name__ == '__main__':
    main()
