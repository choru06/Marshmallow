import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.calendar_core import CalendarStore, SCHEMA, parse_quick_event


class SeriesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'private/events.sqlite3'

    def store(self):
        store = CalendarStore(self.path)
        self.addCleanup(store.close)
        return store

    def add(self, store, day, end_day='', repeat='none', until='', all_day=True):
        return store.save('', 0, day, '작업', all_day, '09:00', '10:00', '', end_day, repeat, until)

    def test_migrate_v1_preserves_id_revision_and_data(self):
        self.path.parent.mkdir(mode=0o700)
        with sqlite3.connect(self.path) as db:
            db.execute(SCHEMA)
            db.execute('PRAGMA user_version=1')
            db.execute('INSERT INTO events VALUES (?,3,?,?,?,?,?,?)', ('a'*32, '2026-12-07', '회의', 0, '09:00', '10:00', '설명'))
        db.close()
        self.path.chmod(0o600)
        store = self.store()
        row = store.view('2026-12-07', False)['events'][0]
        self.assertEqual((row['id'], row['revision'], row['title'], row['endDay'], row['repeat'], row['details']), ('a'*32, 3, '회의', '2026-12-07', 'none', '설명'))
        self.assertEqual(self.store().view('2026-12-07', False)['events'], [row])

    def test_span_crosses_year_and_counts_each_day(self):
        store = self.store()
        event = self.add(store, '2026-12-30', '2027-01-02')
        view = store.view('2027-01-01', True)
        self.assertEqual([r['occurrenceDay'] for r in view['events']], ['2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02'])
        self.assertTrue(all(r['id'] == event and r['day'] == '2026-12-30' for r in view['events']))
        self.assertEqual(sum(d['count'] for d in view['days']), 4)
        self.assertEqual(len(store.view('2027-01-01', False)['events']), 1)

    def test_weekly_and_daily_inclusive_end(self):
        store = self.store()
        self.add(store, '2026-12-01', repeat='weekly', until='2026-12-15')
        self.add(store, '2026-12-07', repeat='daily', until='2026-12-09')
        self.assertEqual([r['occurrenceDay'] for r in store.view('2026-12-07', True)['events']], ['2026-12-07', '2026-12-08', '2026-12-08', '2026-12-09'])
        self.assertEqual(len(store.view('2026-12-15', False)['events']), 1)
        self.assertEqual(store.view('2026-12-22', False)['events'], [])

    def test_monthly_skips_missing_days_and_leap(self):
        store = self.store()
        self.add(store, '2024-01-31', repeat='monthly', until='2024-04-30')
        self.add(store, '2024-01-29', repeat='monthly', until='2024-03-29')
        self.assertEqual(len(store.view('2024-02-29', False)['events']), 1)
        self.assertEqual(len(store.view('2024-03-31', False)['events']), 1)
        self.assertEqual(store.view('2024-04-30', False)['events'], [])

    def test_series_revision_and_validation(self):
        store = self.store()
        event = self.add(store, '2026-12-07', repeat='daily', until='2026-12-10')
        with self.assertRaisesRegex(ValueError, 'invalid-span'):
            self.add(store, '2026-12-07', '2026-12-08', all_day=False)
        with self.assertRaisesRegex(ValueError, 'invalid-repeat'):
            self.add(store, '2026-12-07', '2026-12-08', 'daily', '2026-12-10')
        with self.assertRaisesRegex(ValueError, 'invalid-repeat'):
            self.add(store, '2026-12-07', repeat='weekly', until='2026-12-06')
        store.save(event, 1, '2026-12-07', '수정', True, '', '', '', '', 'none', '')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            store.remove(event, 1)
        self.assertEqual(store.view('2026-12-08', False)['events'], [])
        store.remove(event, 2)
        self.assertEqual(store.view('2026-12-07', False)['events'], [])

    def test_agenda_limit_does_not_truncate_day_counts(self):
        store = self.store()
        self.add(store, '2026-12-07', repeat='daily', until='2026-12-13')
        with patch('apps.native.calendar_core.MAX_EVENTS', 2):
            result = store.view('2026-12-07', True)
        self.assertTrue(result['limited'])
        self.assertEqual(len(result['events']), 2)
        self.assertEqual(sum(d['count'] for d in result['days']), 7)

    def test_month_counts_do_not_cross_scan_each_day(self):
        from apps.native.calendar_core import occurs_on
        store = self.store()
        self.add(store, '2025-01-01', repeat='daily', until='2027-12-31')
        self.add(store, '2026-11-30', '2026-12-02')
        self.add(store, '2026-12-01', repeat='weekly', until='2027-01-12')
        self.add(store, '2026-01-31', repeat='monthly', until='2027-01-31')
        with patch('apps.native.calendar_core.occurs_on', wraps=occurs_on) as calls:
            result = store.view('2026-12-08', False)
        counts = {day['iso']: day['count'] for day in result['days']}
        self.assertEqual(counts['2026-11-30'], 2)
        self.assertEqual(counts['2026-12-01'], 3)
        self.assertEqual(counts['2026-12-02'], 2)
        self.assertEqual(counts['2026-12-08'], 2)
        self.assertEqual(counts['2026-12-31'], 2)
        self.assertEqual(counts['2027-01-05'], 2)
        self.assertEqual(len(result['events']), 2)
        self.assertFalse(result['limited'])
        self.assertLessEqual(calls.call_count, 4)

    def test_month_counts_respect_supported_date_bounds(self):
        store = self.store()
        self.add(store, '2100-12-25', repeat='daily', until='2100-12-31')
        result = store.view('2100-12-31', False)
        self.assertEqual(sum(day['count'] for day in result['days']), 7)
        self.assertTrue(all(day['count'] == 0 for day in result['days'] if not day['allowed']))
        self.assertEqual(len(result['events']), 1)

    def test_quick_event_preview_and_search(self):
        preview = parse_quick_event('내일 오후 3시 치과', '2026-12-08')
        self.assertEqual((preview['day'], preview['start'], preview['end'], preview['title']), ('2026-12-09', '15:00', '16:00', '치과'))
        self.assertEqual(parse_quick_event('오늘 오전 12시 작업', '2026-12-08')['start'], '00:00')
        self.assertTrue(parse_quick_event('모레 작업', '2026-12-08')['allDay'])
        self.assertEqual(parse_quick_event('2027-01-01 09:30 회의', '2026-12-08')['end'], '10:30')
        for invalid in ('내일 오후 13시 치과', '내일 23:30 작업', '오늘 10:99 작업', '다음 주 작업', '오늘 오후 3시'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_quick_event(invalid, '2026-12-08')
        store = self.store()
        event = store.save('', 0, preview['day'], preview['title'], False, preview['start'], preview['end'], '정기 검진')
        self.assertEqual(store.search('치과 검진')[0]['id'], event)
        self.assertEqual(store.search('없음'), [])
        self.assertEqual(store.search(''), [])

    def test_quick_event_explicit_time_ranges(self):
        for text,start,end,title in [('오늘 14:00-15:30 회의','14:00','15:30','회의'),('내일 오후 3시 ~ 오후 4시 30분 렌더 검토','15:00','16:30','렌더 검토'),('오늘 오전 11시 55분–12:15 점심','11:55','12:15','점심'),('오늘 23:30～23:59 마감','23:30','23:59','마감'),('오늘 0:00〜00:01 시작','00:00','00:01','시작'),('오늘 09:15 - 09:45 작업 A-B','09:15','09:45','작업 A-B')]:
            p = parse_quick_event(text,'2026-12-08')
            self.assertEqual((p['start'],p['end'],p['title'],p['allDay']),(start,end,title,False))
        self.assertEqual(parse_quick_event('내일 23:30-23:59 작업','2024-02-28')['day'],'2024-02-29')
        self.assertEqual(parse_quick_event('내일 23:30-23:59 작업','2026-12-31')['day'],'2027-01-01')
        for text,today in [('내일 14:00-15:00 작업','2100-12-31'),('2025-02-29 10:00-11:00 작업','2026-12-08')]:
            with self.assertRaises(ValueError):
                parse_quick_event(text,today)

    def test_quick_event_malformed_ranges_never_become_default_duration(self):
        for text in ('오늘 14:00 - 13:30 역순','오늘 14:00~14:00 중복','오늘 23:30~00:30 자정','오늘 23:00~24:00 자정','오늘 14:00~15:99 잘못','오늘 14:00 ~ 15:00','오늘 14:00 ~ 작업','오늘 14:00~15:00~16:00 작업','오늘 오후 3시~4시 작업','오늘 오후 3시 30분','오늘 09:00abc','오늘 09:00~09:30abc','오늘 14:00 ~','오늘 09:00~09:30 - 10:00 작업','오늘 14:00~15:00 '+ 'x'*121):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_quick_event(text,'2026-12-08')

    def test_quick_event_range_minutes_match_reference(self):
        for first in range(0,1440,7):
            for last in [first,first+1,min(first+60,1439),max(0,first-1),1439]:
                start=f'{first//60:02}:{first%60:02}';end=f'{last//60:02}:{last%60:02}'
                text=f'오늘 {start}–{end} 작업'
                if first<last<1440:
                    p=parse_quick_event(text,'2026-12-08')
                    self.assertEqual((p['start'],p['end']),(start,end))
                else:
                    with self.assertRaises(ValueError):
                        parse_quick_event(text,'2026-12-08')

    def test_week_counts_without_cross_scan_and_preserve_agenda_cap(self):
        from apps.native import calendar_core as core
        store = self.store()
        for _ in range(32):
            self.add(store, '2026-12-07', repeat='daily', until='2026-12-13')
        with patch.object(core, 'MAX_EVENTS', 40), \
                patch.object(core, 'civil', wraps=core.civil) as parsed, \
                patch.object(core, 'occurs_on', wraps=core.occurs_on) as checks:
            result = store.view('2026-12-07', True)
        self.assertEqual([d['count'] for d in result['days']], [32] * 7)
        self.assertTrue(result['limited'])
        self.assertEqual([r['occurrenceDay'] for r in result['events']],
                         ['2026-12-07'] * 32 + ['2026-12-08'] * 8)
        ordered = sorted(r['id'] for r in result['events'][:32])
        self.assertEqual([r['id'] for r in result['events'][:32]], ordered)
        self.assertEqual([r['id'] for r in result['events'][32:]], ordered[:8])
        self.assertEqual(parsed.call_count, 3)
        checks.assert_not_called()

    def test_weekly_monthly_leap_and_maximum_date_boundary(self):
        store = self.store()
        leap = self.add(store, '2024-01-29', repeat='monthly', until='2024-03-29')
        last = self.add(store, '2024-01-31', repeat='monthly', until='2024-03-31')
        self.assertEqual([r['id'] for r in store.view('2024-02-29', True)['events']], [leap])
        result = store.view('2024-03-31', True)
        self.assertEqual([r['id'] for r in result['events']], [leap, last])
        self.add(store, '2100-12-25', repeat='daily', until='2100-12-31')
        result = store.view('2100-12-31', True)
        self.assertTrue(all(day['count'] == 0 for day in result['days'] if not day['allowed']))
        self.assertEqual(sum(day['count'] for day in result['days']), 5)
