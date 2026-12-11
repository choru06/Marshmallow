"""Natural Korean month/day quick entry, with explicit year and leap-day rules."""
from datetime import date, timedelta
import unittest

from apps.native.calendar_core import parse_quick_event


class QuickMonthDayTests(unittest.TestCase):
    def test_next_occurrence_includes_today(self):
        for source, today, expected in (
            ('12월 25일 휴일', '2026-12-10', '2026-12-25'),
            ('12월10일 마감', '2026-12-10', '2026-12-10'),
            ('12월 9일 검토', '2026-12-10', '2027-12-09'),
            ('1월1일 신년', '2026-12-31', '2027-01-01'),
            ('02월 01일 작업', '2026-01-31', '2026-02-01'),
        ):
            with self.subTest(source=source, today=today):
                draft = parse_quick_event(source, today)
                self.assertEqual((draft['day'], draft['endDay']), (expected, expected))
                self.assertTrue(draft['allDay'])

    def test_explicit_year_preserves_past_date_and_time(self):
        for source, day, start, end in (
            ('2027년 1월 2일 오후3시 회의', '2027-01-02', '15:00', '16:00'),
            ('2026년1월2일 09:30-10:15 회의', '2026-01-02', '09:30', '10:15'),
            ('1900년 1월 1일 오전12시 회의', '1900-01-01', '00:00', '01:00'),
            ('2100년12월31일 오후11시~오후11시30분 회의', '2100-12-31', '23:00', '23:30'),
        ):
            with self.subTest(source=source):
                draft = parse_quick_event(source, '2026-12-10')
                self.assertEqual((draft['day'], draft['start'], draft['end'], draft['title']),
                                 (day, start, end, '회의'))
                self.assertFalse(draft['allDay'])

    def test_leap_day_skips_non_leap_years_without_clamping(self):
        for today, expected in (
            ('2023-03-01', '2024-02-29'), ('2024-02-29', '2024-02-29'),
            ('2024-03-01', '2028-02-29'), ('2095-12-31', '2096-02-29'),
        ):
            with self.subTest(today=today):
                self.assertEqual(parse_quick_event('2월29일 기념', today)['day'], expected)

    def test_invalid_dates_never_roll_over_or_become_titles(self):
        for source, today in (
            ('0월1일 작업', '2026-12-10'), ('13월1일 작업', '2026-12-10'),
            ('4월31일 작업', '2026-12-10'), ('2월30일 작업', '2026-12-10'),
            ('2023년 2월29일 작업', '2026-12-10'), ('1900년 2월29일 작업', '2026-12-10'),
            ('1899년12월31일 작업', '2026-12-10'), ('2101년1월1일 작업', '2026-12-10'),
            ('2월29일 작업', '2096-03-01'), ('1월1일 작업', '2100-12-31'),
            ('12월10일', '2026-12-10'), ('2027년 1월 회의', '2026-12-10'),
            ('12월10일 오후3시~4시 회의', '2026-12-10'),
            ('12월10일 23:30~00:30 회의', '2026-12-10'),
            ('12월10일 14:00-15:00', '2026-12-10'),
        ):
            with self.subTest(source=source, today=today), self.assertRaises(ValueError):
                parse_quick_event(source, today)

    def test_all_valid_month_days_match_next_calendar_occurrence(self):
        today = date(2026, 12, 10)
        expected = {}
        day = today
        # Independent day-by-day reference spans the next leap day.
        while day <= date(2028, 2, 29):
            expected.setdefault((day.month, day.day), day.isoformat())
            day += timedelta(days=1)
        self.assertEqual(len(expected), 366)
        for (month, day), iso in expected.items():
            with self.subTest(month=month, day=day):
                draft = parse_quick_event(f'{month}월{day}일 작업', today.isoformat())
                self.assertEqual(draft['day'], iso)
