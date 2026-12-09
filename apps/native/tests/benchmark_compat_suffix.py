# SPDX-License-Identifier: MIT
"""Compare the original compatibility candidate in real directory scans.
python -m apps.native.tests.benchmark_compat_suffix /tmp/files-compat-baseline.py
"""
import importlib.util
import math
import os
from pathlib import Path
import random
import stat
import sys
import tempfile
import time
from unittest.mock import patch
from apps.native import files, files_compat

spec = importlib.util.spec_from_file_location('apps.native.files_compat_baseline', sys.argv[1])
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)
new = files_compat.compat_candidate


def main():
    rng = random.Random(9182)
    checked = 0
    modes = [stat.S_IFREG | 0o644, stat.S_IFREG | 0o755, stat.S_IFDIR | 0o755,
             stat.S_IFLNK | 0o777, stat.S_IFIFO]

    def compare(path):
        nonlocal checked
        for mode in modes:
            assert old.compat_candidate(path, mode) == new(path, mode), repr(path)
            checked += 1

    for i in range(65536):
        compare('/foo/a' + chr(i) + '.EXE')
    for _ in range(20000):
        compare(rng.choice(['/','//','/foo/','relative/','/foo//','']) +
                ''.join(rng.choices('aA. /-_é한😀\udcff', k=rng.randrange(0,40))) +
                rng.choice(sorted(files_compat.COMPAT_SUFFIXES) + ['', '.', '/', '/.', '.BLEND', '.TXT']))
    for path in [None, Path('/foo/x.exe'), '/', '/foo/.', '/foo/..', '/foo/.exe',
                 '/foo/..exe', '/foo/a.exe/', '/foo/a.exe/.', '/foo/a.exe//',
                 '/foo/a.exe/..', '/foo/a.exe.', '/'+'a'*4095, '/'+'a'*4096]:
        compare(path)
    print('parity', checked, flush=True)

    def quantiles(v):
        return [round(sorted(v)[math.ceil(len(v)*p)-1],3) for p in (.5,.95,.99)]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name,count in [('small',100), ('medium',1000), ('large',4995)]:
            folder = root / name
            folder.mkdir()
            for i in range(count):
                suffix = ['.blend','.EXE','.PNG','.txt','.py','','.obj','.dll','.JPG','.bin'][i%10]
                path = folder / f'프로젝트-{i}{suffix}'
                path.touch()
                if i%11==0:
                    path.chmod(0o755)
            (folder/'.hidden.exe').touch()
            (folder/'a.').touch()
            (folder/'directory').mkdir()
            (folder/'link.exe').symlink_to(folder/'a.')
            os.mkfifo(folder/'fifo')
            with patch.object(files,'compat_candidate',old.compat_candidate):
                before = files.scan_directory(str(folder))
            assert before == files.scan_directory(str(folder))
            results = [[],[]]
            for i in range(106):
                for k in ([0,1] if i%2==0 else [1,0]):
                    with patch.object(files,'compat_candidate',(old.compat_candidate,new)[k]):
                        start = time.perf_counter_ns()
                        files.scan_directory(str(folder))
                        elapsed = (time.perf_counter_ns()-start)/1e6
                    if i>=5:
                        results[k].append(elapsed)
            print(name,count+5,[quantiles(v) for v in results],flush=True)


if __name__=='__main__':
    main()
