"""Run against a saved task_store.py: python -m apps.native.tests.benchmark_task_search_cache BASELINE."""
from contextlib import closing
import importlib.util
from pathlib import Path
import statistics
import sys
import tempfile
import time

from apps.native import task_store as candidate


def run(baseline, kind, queries):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'private/tasks.sqlite3'
        with closing(candidate.TaskStore(path)) as current:
            unicode_body = ('Cafe\u0301 한 모델링 텍스처 alpha ' * 40)[:1000]
            checklist = '\n'.join('- [ ] ' + '메시' * 30 for _ in range(8))
            rows = []
            for i in range(2000):
                if kind == 'ascii':
                    body = ('ASCII alpha ' * 85) + str(i)
                else:
                    body = unicode_body if kind == 'template' else unicode_body + str(i)
                rows.append((f'{i:032x}', 1, f'Task {i:04}', '프로젝트', '', body,
                             checklist if kind != 'ascii' else '- [ ] UV', 0))
            with current.transaction():
                current.db.executemany('INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?)', rows)
            with closing(baseline.TaskStore(path)) as original:
                stores = (original, current)
                for query in queries:
                    def view(index):
                        return stores[index].view('2026-12-09', 'all', '', query)
                    assert view(0) == view(1)
                    samples = [[], []]
                    for i in range(7):
                        for index in ([0, 1] if i % 2 == 0 else [1, 0]):
                            start = time.perf_counter_ns()
                            result = view(index)
                            elapsed = (time.perf_counter_ns() - start) / 1e6
                            del result
                            if i:
                                samples[index].append(elapsed)
                    print(kind, repr(query), 'p50 ms',
                          [round(statistics.median(values), 3) for values in samples], flush=True)


def main():
    if len(sys.argv) != 2:
        raise SystemExit('supply baseline task_store.py')
    spec = importlib.util.spec_from_file_location('apps.native._task_baseline', Path(sys.argv[1]))
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    run(baseline, 'template', ['missing', 'café 한', 'task'])
    run(baseline, 'unique', ['missing'])
    run(baseline, 'ascii', ['missing'])


if __name__ == '__main__':
    main()
