"""Paired ZIP creation name-preflight benchmark (no compression or I/O)."""
import statistics
import time
from apps.native import archive_zip as m
from apps.native.tests.test_archive_create_names import baseline, plan


def main():
    for label, paths in (
        ('flat',[(f'asset{i}.blend',False) for i in range(4999)]),
        ('nested',[(f'프로젝트/텍스처/Cafe\u0301/재질/4K/{i}.png',False) for i in range(4999)]),
    ):
        rows = plan([('',True)] + paths)
        funcs = (baseline, m._check_create_names)
        samples = [[],[]]
        for i in range(42):
            for j in (i%2,1-i%2):
                start = time.perf_counter_ns()
                funcs[j]('Asset Library', rows)
                elapsed = (time.perf_counter_ns()-start)/1e6
                if i:
                    samples[j].append(elapsed)
        print(label, [(statistics.median(s),sorted(s)[38]) for s in samples])


if __name__ == '__main__':
    main()
