#!/usr/bin/env python3
"""Fresh process import, real scan and first explicit compatibility inspection."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def child(root, directory):
    sys.path.insert(0, root)
    modules = set(sys.modules)
    start = time.perf_counter_ns()
    from apps.native.files import scan_directory
    from apps.native.files_compat import inspect_compat
    imported = time.perf_counter_ns()
    snap = scan_directory(directory)
    scanned = time.perf_counter_ns()
    scan_modules = sorted(set(sys.modules) - modules)
    target = str(Path(directory) / 'app.exe')
    report = inspect_compat(target, snap['identities'][target], lookup=lambda _: None)
    inspected = time.perf_counter_ns()
    print(json.dumps({'elapsed_ms': {'import': (imported-start)/1e6,
                                      'import_scan': (scanned-start)/1e6,
                                      'first_inspection': (inspected-scanned)/1e6,
                                      'all': (inspected-start)/1e6},
                      'scan_modules': scan_modules, 'snapshot': snap,
                      'inspection': report}, ensure_ascii=True, allow_nan=False))


def main():
    if len(sys.argv) == 4 and sys.argv[1] == '--child':
        return child(*sys.argv[2:])
    if len(sys.argv) != 3:
        raise SystemExit('provide baseline and candidate checkouts')
    roots = [str(Path(x).resolve()) for x in sys.argv[1:]]
    revisions = [subprocess.check_output(['git','-C',root,'rev-parse','HEAD'],text=True).strip()
                 for root in roots]
    if revisions[0] == revisions[1]:
        raise ValueError('identical revisions')
    raw = [[], []]
    modules = [None, None]
    expected = None
    with tempfile.TemporaryDirectory(prefix='mallow-compat-bench-') as directory:
        root = Path(directory)
        (root / 'app.exe').write_bytes(b'MZ')
        for i in range(99):
            (root / f'asset-{i:03d}.txt').write_text('fixture',encoding='utf-8')
        for i in range(-4, 101):
            for j in ((0,1) if i%2==0 else (1,0)):
                result = subprocess.run([sys.executable,'-I','-B',str(Path(__file__).resolve()),
                    '--child', roots[j], directory], check=True, capture_output=True, text=True, timeout=30)
                row = json.loads(result.stdout)
                payload = row.pop('snapshot'), row.pop('inspection')
                if expected is None:
                    expected = payload
                if payload != expected:
                    raise ValueError('scan or inspection changed')
                current = row.pop('scan_modules')
                if modules[j] is None:
                    modules[j] = current
                if current != modules[j]:
                    raise ValueError('module set changed')
                if i>=0:
                    raw[j].append(row['elapsed_ms'])
    def summarize(rows):
        result = {}
        for key in rows[0]:
            vals = sorted(row[key] for row in rows)
            result[key] = {f'p{int(q*100)}': vals[math.ceil(len(vals)*q)-1] for q in (.5,.95,.99)}
        return result
    print(json.dumps(dict(revisions=revisions,python=sys.version,scope='fresh interpreter, OS cache not dropped',
        samples=101,modules=modules,raw=raw,summary=[summarize(rows) for rows in raw]),indent=2))


if __name__ == '__main__':
    main()
