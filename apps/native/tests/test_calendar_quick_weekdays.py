"""Korean weekday quick-entry semantics and compatibility boundaries."""
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest

from apps.native.calendar_core import CalendarStore, parse_quick_event, view_days


class QuickWeekdayTests(unittest.TestCase):
    def test_weekday_resolution_matches_calendar_grid(self):
        for i in range(7):
            today = date(2026, 12, 7) + timedelta(days=i)
            this_week = view_days(today.isoformat(), True)
            next_week = view_days((today + timedelta(days=7)).isoformat(), True)
            for j, weekday in enumerate('월화수목금토일'):
                for prefix, expected in (
                    ('', (this_week if j >= i else next_week)[j]['iso']),
                    ('이번 주 ', this_week[j]['iso']),
                    ('다음 주 ', next_week[j]['iso']),
                ):
                    with self.subTest(today=today, prefix=prefix, weekday=weekday):
                        draft = parse_quick_event(f'{prefix}{weekday}요일 작업', today.isoformat())
                        self.assertEqual(draft['day'], expected)
                        self.assertEqual(draft['endDay'], expected)
                        self.assertEqual(draft['title'], '작업')
                        self.assertTrue(draft['allDay'])

    def test_compact_week_and_clock(self):
        for text, day, start, end in (
            ('다음주금요일 오전9시~오전10시30분 회의', '2026-12-18', '09:00', '10:30'),
            ('이번주 목요일 오후3시30분 작업', '2026-12-10', '15:30', '16:30'),
            ('금요일 오전12시 작업', '2026-12-11', '00:00', '01:00'),
            ('오늘 오후12시 점심', '2026-12-10', '12:00', '13:00'),
        ):
            with self.subTest(text=text):
                draft = parse_quick_event(text, '2026-12-10')
                self.assertEqual((draft['day'], draft['start'], draft['end'], draft['allDay']),
                                 (day, start, end, False))

    def test_leap_year_year_end_and_supported_bounds(self):
        for text, today, expected in (
            ('목요일 작업', '2024-02-28', '2024-02-29'),
            ('금요일 작업', '2026-12-31', '2027-01-01'),
            ('다음 주 월요일 작업', '2026-12-31', '2027-01-04'),
            ('이번 주 월요일 작업', '1900-01-01', '1900-01-01'),
        ):
            with self.subTest(text=text, today=today):
                self.assertEqual(parse_quick_event(text, today)['day'], expected)
        for text in ('토요일 작업', '다음 주 월요일 작업'):
            with self.assertRaises(ValueError):
                parse_quick_event(text, '2100-12-31')

    def test_malformed_inputs_and_ambiguous_ranges_are_rejected(self):
        for text in ('다음 주 작업', '이번 주 금요일', '지난 주 월요일 작업',
                     '월요일 오후13시 작업', '금요일 오전9시61분 작업',
                     '금요일 오후3시~4시 작업', '금요일 23:30~00:30 작업',
                     '금요일 14:00~15:00~16:00 작업', '금요일 14:00~15:00',
                     '금요일 14:00~15:00 ' + 'x' * 121):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_quick_event(text, '2026-12-10')

    def test_original_formats(self):
        for text, day, start, end in (
            ('오늘 작업', '2026-12-10', '', ''),
            ('내일 오후 3시 치과', '2026-12-11', '15:00', '16:00'),
            ('모레 14:00-15:30 검토', '2026-12-12', '14:00', '15:30'),
            ('2027-01-01 09:30 회의', '2027-01-01', '09:30', '10:30'),
        ):
            with self.subTest(text=text):
                draft = parse_quick_event(text, '2026-12-10')
                self.assertEqual((draft['day'], draft['start'], draft['end']), (day, start, end))

    def test_preview_has_no_write_and_explicit_save_uses_resolved_date(self):
        with tempfile.TemporaryDirectory() as root:
            store = CalendarStore(Path(root) / 'private/events.sqlite3')
            try:
                draft = parse_quick_event('다음 주 금요일 오후3시 회의', '2026-12-10')
                self.assertEqual(store.search('회의'), [])
                event_id = store.save('', 0, draft['day'], draft['title'], draft['allDay'],
                                      draft['start'], draft['end'], draft['details'])
                self.assertEqual(store.view('2026-12-18', False)['events'][0]['id'], event_id)
                self.assertEqual(store.view('2026-12-11', False)['events'], [])
            finally:
                store.close()
