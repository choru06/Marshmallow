"""Repeated search benchmark: python -m apps.native.tests.benchmark_pdf_search."""
import statistics
import time
from apps.native import pdf_core as core
from apps.native.tests.test_pdf_search_cache import text_pdf


def main():
    docs,pages=(),()
    for tag, count in [('Alpha',120),('Beta',80)]:
        raw=text_pdf([f'{tag} page {i:03d} Blender asset {i%13:02d} ' * 35 for i in range(count)])
        docs,pages=core.append_document(docs,pages,core.load_document(tag,raw))
    for warm in (False,True):
        samples=[[],[]]
        expected=None
        for round in range(8):
            for variant in ([0,1] if round%2==0 else [1,0]):
                cache=core.SearchCache() if variant else None
                if warm and cache is not None:
                    core.search_pages(docs,pages,'Blender',cache=cache)
                start=time.perf_counter_ns()
                result=core.search_pages(docs,pages,'asset 01',cache=cache)
                elapsed=(time.perf_counter_ns()-start)/1e6
                if expected is None:
                    expected=result
                assert expected==result
                if round:
                    samples[variant].append(elapsed)
        print('warm' if warm else 'cold', 'raw_ms',samples,'median_ms',[statistics.median(s) for s in samples])


if __name__=='__main__':
    main()
