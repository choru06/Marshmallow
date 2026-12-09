"""A month view indexes its day-of-month cells once, preserving recurrence."""
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from apps.native import calendar_core as core


def fill(store, mode):
    with store.transaction():
        store.db.execute('DELETE FROM events')
        rows = []
        for i in range(2000):
            rule = {'dense': 'daily', 'sparse': 'none', 'monthly': 'monthly',
                    'mixed': ('daily', 'monthly', 'weekly', 'none')[i % 4]}[mode]
            start = (date(2026, 12, 1) if rule == 'none' else date(2025, 1, 1))
            if mode != 'dense':
                start += timedelta(days=i % 31)
            rows.append((f'{i:032x}', 1, start.isoformat(), f'일정 {i % 13}', 1,
                         '', '', '', start.isoformat(), rule,
                         '' if rule == 'none' else '2027-12-31'))
        store.db.executemany('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)


def oracle(store, selected, weekly):
    days = core.view_days(selected, weekly)
    rows = []
    for row in store.db.execute('SELECT * FROM events ORDER BY allDay DESC,start,title,id'):
        row = dict(row)
        row['allDay'] = bool(row['allDay'])
        start = date.fromisoformat(row['day'])
        end = date.fromisoformat(row['endDay'] if row['repeat'] == 'none' else row['repeatUntil'])
        rows.append((row, start, end))
    events = []
    limited = False
    for day in days:
        target = date.fromisoformat(day['iso'])
        hits = [row for row, start, end in rows if day['allowed'] and
                core.occurs_on(start, end, row['repeat'], target)]
        day['count'] = len(hits)
        if weekly or day['iso'] == selected:
            remaining = core.MAX_EVENTS - len(events)
            limited |= len(hits) > remaining
            events.extend(dict(row, occurrenceDay=day['iso']) for row in hits[:remaining])
    return dict(days=days, events=events, limited=limited,
                label=days[0]['iso'] + ' ~ ' + days[-1]['iso'] if weekly else selected[:7])


class MonthIndexTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = self.enterContext(closing(core.CalendarStore(root / 'private' / 'events.sqlite3')))

    def test_month_grid_numbers_read_only_once(self):
        fill(self.store, 'monthly')
        expected = oracle(self.store, '2026-12-08', False)
        reads = 0
        class Day(dict):
            def __getitem__(self, key):
                nonlocal reads
                if key == 'number':
                    reads += 1
                return super().__getitem__(key)
        real = core.view_days
        with patch.object(core, 'view_days', side_effect=lambda *args: [Day(d) for d in real(*args)]):
            got = self.store.view('2026-12-08', False)
        self.assertEqual(got, expected)
        self.assertLessEqual(reads, 42)

    def test_all_modes_and_unchanged_week_path(self):
        for mode in ('dense', 'sparse', 'monthly', 'mixed'):
            fill(self.store, mode)
            for weekly in (False, True):
                with self.subTest(mode=mode, weekly=weekly):
                    self.assertEqual(self.store.view('2026-12-08', weekly),
                                     oracle(self.store, '2026-12-08', weekly))

    def test_seeded_civil_boundaries_and_month_ends(self):
        rng = random.Random(9021)
        rows = []
        for i in range(1000):
            start = core.MIN_DATE + timedelta(days=rng.randrange((core.MAX_DATE-core.MIN_DATE).days + 1))
            end = min(core.MAX_DATE, start + timedelta(days=rng.randrange(1, 20000)))
            rule = rng.choice(('monthly', 'monthly', 'weekly', 'daily', 'none'))
            rows.append((f'{i:032x}', 1, start.isoformat(), f'작업 {i % 9}', 1,
                         '', '', '', (end if rule == 'none' else start).isoformat(), rule,
                         '' if rule == 'none' else end.isoformat()))
        with self.store.transaction():
            self.store.db.executemany('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)', rows)
        selected = ['1900-01-01', '1900-02-28', '2000-02-29', '2024-02-29',
                    '2024-03-31', '2100-02-28', '2100-12-31']
        selected.extend((core.MIN_DATE + timedelta(days=rng.randrange((core.MAX_DATE-core.MIN_DATE).days + 1))).isoformat()
                        for _ in range(64))
        for value in selected:
            for weekly in (False, True):
                with self.subTest(value=value, weekly=weekly):
                    self.assertEqual(self.store.view(value, weekly), oracle(self.store, value, weekly))
