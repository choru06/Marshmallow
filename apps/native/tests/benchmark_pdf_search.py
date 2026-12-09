"""Actual PDFium cold duplicate-page search comparison against another checkout."""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time


def worker(root):
    sys.path.insert(0,str(root))
    from apps.native import pdf_core as core
    # Load the benchmark's local fixture generator, not a baseline test.
    import importlib.util
    spec=importlib.util.spec_from_file_location('fixture',Path(__file__).with_name('test_pdf_search_cache.py'))
    fixture=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    doc=core.load_document('fixture.pdf',fixture.text_pdf([f'Blender asset page {i:02d} ' * 100 for i in range(40)]))
    docs,pages=core.append_document((),(),doc)
    layout=pages*5
    start=time.perf_counter_ns()
    result=core.search_pages(docs,layout,'page 01',cache=core.PdfTextCache(0))
    elapsed=(time.perf_counter_ns()-start)/1e6
    assert result==[1,41,81,121,161],result
    print(json.dumps(elapsed))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--worker',type=Path)
    p.add_argument('--baseline',type=Path)
    p.add_argument('--candidate',type=Path)
    args=p.parse_args()
    if args.worker:
        worker(args.worker.resolve())
        return
    if not args.baseline or not args.candidate or args.baseline.resolve()==args.candidate.resolve():
        p.error('distinct checkout roots required')
    roots=[args.baseline.resolve(),args.candidate.resolve()]
    samples=[[],[]]
    for i in range(8):
        for k in ([0,1] if i%2==0 else [1,0]):
            result=json.loads(subprocess.check_output([sys.executable,'-B',str(Path(__file__).resolve()),
                '--worker',str(roots[k])],text=True,timeout=30))
            if i:
                samples[k].append(result)
    print('samples_ms=',samples,'median_ms=',[statistics.median(s) for s in samples])


if __name__=='__main__':
    main()
