"""Benchmark the restore transaction with prevalidated rows, excluding JSON I/O."""
import argparse
import importlib.util
from pathlib import Path
import sqlite3
import statistics
import sys
import tempfile
import time
from unittest.mock import patch


def worker(root):
    sys.path.insert(0, str(root))
    from apps.native import notes_backup as backup
    from apps.native.notes_store import NotesStore
    for name, body, count in (('short', 'hello', 512),
                              ('large_unicode', '😀' * 16000, 400),
                              ('large_ascii', 'a' * 64000, 400)):
        rows = [dict(zip(backup.FIELDS, (f'{i:032x}', 'Title', body, 1, 1, 0, 0, 'tag')))
                for i in range(count)]
        with tempfile.TemporaryDirectory() as tmp:
            store = NotesStore(Path(tmp) / 'notes.sqlite3')
            try:
                with patch.object(backup, '_read', return_value=rows):
                    backup.import_notes(store, None)
                    samples = []
                    for i in range(25):
                        start = time.perf_counter_ns()
                        result = backup.import_notes(store, None)
                        elapsed = (time.perf_counter_ns() - start) / 1e6
                        assert result == dict(added=0, skipped=count, conflicts=0)
                        if i >= 5:
                            samples.append(elapsed)
                    print(name, f'p50={statistics.median(samples):.3f}ms')
            finally:
                store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    worker(parser.parse_args().root.resolve())
