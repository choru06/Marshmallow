"""Alternating paired calendar views with an identical real SQLite database."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from apps.native.calendar_core import CalendarStore
from apps.native.tests.test_calendar_month_index import fill


def load_baseline(path):
    spec = spec_from_file_location('apps.native.calendar_baseline', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CalendarStore


def main(path):
    old = load_baseline(path)
    with TemporaryDirectory() as tmp:
        store = CalendarStore(Path(tmp) / 'private' / 'events.sqlite3')
        try:
            for mode in ('dense', 'sparse', 'monthly', 'mixed'):
                fill(store, mode)
                funcs = (lambda: old.view(store, '2026-12-08', False),
                         lambda: store.view('2026-12-08', False))
                assert funcs[0]() == funcs[1]()
                samples = [[], []]
                for i in range(57):
                    for j in (0, 1) if i % 2 == 0 else (1, 0):
                        start = perf_counter_ns()
                        funcs[j]()
                        elapsed = (perf_counter_ns() - start) / 1e6
                        if i >= 6:
                            samples[j].append(elapsed)
                print(json.dumps(dict(mode=mode, samples=samples,
                                      median_ms=[median(v) for v in samples])))
        finally:
            store.close()


if __name__ == '__main__':
    main(sys.argv[1])
