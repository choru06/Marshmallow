"""Measure CalendarStore.view on the same 2,000-event fixture across checkouts."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from datetime import date, timedelta
from statistics import median
from apps.native.calendar_core import CalendarStore


def main():
    with TemporaryDirectory() as tmp:
        store = CalendarStore(Path(tmp) / "private/events.sqlite3")
        try:
            for mode in ("dense", "sparse", "monthly"):
                with store.transaction():
                    store.db.execute("DELETE FROM events")
                    rows = []
                    for i in range(2000):
                        start = (date(2026, 12, 1) if mode == "sparse" else date(2025, 1, 1))
                        if mode != "dense":
                            start += timedelta(days=i % 31)
                        rule = {"dense": "daily", "sparse": "none", "monthly": "monthly"}[mode]
                        rows.append((f"{i:032x}", 1, start.isoformat(), f"일정 {i % 13}", 1,
                                     "", "", "", start.isoformat(), rule,
                                     "" if mode == "sparse" else "2027-12-31"))
                    store.db.executemany("INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
                samples = []
                for i in range(56):
                    start_ns = perf_counter_ns()
                    store.view("2026-12-08", False)
                    if i >= 5:
                        samples.append((perf_counter_ns() - start_ns) / 1e6)
                print(f"{mode}: p50={median(samples):.3f} ms, p95={sorted(samples)[48]:.3f} ms")
        finally:
            store.close()


if __name__ == "__main__":
    main()
