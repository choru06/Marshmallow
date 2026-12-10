"""QML bridge for private local calendar; no shell or network integration."""
from datetime import date
import sqlite3

from PySide6.QtCore import QObject, Property, Slot
from .planning_backup_host import PlanningBackupHost
from .host import AppHost
from .calendar_core import CalendarStore, data_path, step_date, step_month, shift_day, civil, parse_quick_event, event_content, view_days


class CalendarHost(AppHost):
    def __init__(self, *args, calendar_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        store_path = calendar_path if calendar_path is not None else data_path()
        try:
            self._store = CalendarStore(store_path)
        except (OSError, ValueError, sqlite3.Error):
            pass
        self._backup = PlanningBackupHost('calendar', store_path if self._store is not None else None, self)

    @Property(QObject, constant=True)
    def planningBackup(self):
        return self._backup

    @Property(bool, constant=True)
    def calendarAvailable(self):
        return self._store is not None

    @staticmethod
    def _revision(value):
        if type(value) is float and value.is_integer() and 0 <= value <= 2**53 - 1:
            return int(value)
        return value

    def _call(self, method, *args):
        if self._store is None:
            return {'ok': False, 'error': '일정 저장소를 열 수 없습니다. 기존 데이터는 수정하지 않았습니다.'}
        try:
            return {'ok': True, 'value': method(*args)}
        except (OSError, ValueError, sqlite3.Error, OverflowError) as exc:
            messages = {'invalid-date': '날짜를 YYYY-MM-DD 형식으로 확인하세요 (1900~2100년).',
                        'invalid-time': '시각은 HH:MM 형식이며 종료가 시작보다 늦어야 합니다.',
                        'invalid-span': '여러 날 일정은 종일 일정만 가능하며 종료일은 시작일 이후여야 합니다.',
                        'invalid-repeat': '반복 일정은 하루 일정만 가능하며 반복 종료일을 확인하세요.',
                        'invalid-content': '제목(120자)과 설명(2000자)을 확인하세요.',
                        'event-limit': '일정은 최대 2000개입니다.',
                        'quick-format': '오늘/내일/모레, 요일, 이번 주/다음 주 요일, 12월 25일, 2027년 1월 2일 또는 YYYY-MM-DD 다음에 제목을 입력하세요. 시간은 오후3시, 15:30 또는 14:00-15:30 형식입니다.',
                        'conflict': '다른 창에서 일정이 변경되었습니다. 닫고 새로고침하세요.'}
            return {'ok': False, 'error': messages.get(str(exc), '일정 작업을 완료하지 못했습니다. 입력 및 저장소를 확인하세요.')}

    @Slot(result=str)
    def localToday(self):
        return date.today().isoformat()

    @Slot(str, result=bool)
    def validCalendarDay(self, value):
        try:
            civil(value)
            return True
        except ValueError:
            return False

    @Slot(str, int, bool, result=str)
    def stepCalendar(self, value, amount, weekly):
        try:
            return step_date(value, amount, weekly)
        except ValueError:
            return value

    @Slot(str, int, int, result=str)
    def stepCalendarMonth(self, value, amount, preferred_day):
        try:
            return step_month(value, amount, preferred_day)
        except ValueError:
            return value

    @Slot(str, int, result=str)
    def shiftCalendarDay(self, value, amount):
        try:
            return shift_day(value, amount)
        except ValueError:
            return value

    @Slot(str, result='QVariantMap')
    def previewQuickEvent(self, value):
        return self._call(parse_quick_event, value, self.localToday())

    @Slot(str, result='QVariantMap')
    def searchCalendar(self, query):
        return self._call(self._store.search if self._store else None, query)

    @Slot(str, bool, result='QVariantList')
    def calendarDays(self, value, weekly):
        # Date navigation remains available without a readable event store.
        try:
            return view_days(value, weekly)
        except (ValueError, OverflowError):
            return []

    @Slot(str, bool, result='QVariantMap')
    def calendarView(self, value, weekly):
        return self._call(self._store.view if self._store else None, value, weekly)

    @Slot(str, 'QVariant', str, str, bool, str, str, str, result='QVariantMap')
    def saveEvent(self, event_id, revision, day, title, all_day, start, end, details):
        return self._call(self._store.save if self._store else None, event_id,
                          self._revision(revision), day, title, all_day, start, end, details)

    @Slot(str, str, bool, str, str, str, str, str, str, result=str)
    def validateEventDraft(self, day, title, all_day, start, end, details, end_day, repeat, until):
        result = self._call(event_content, day, title, all_day, start, end, details, end_day, repeat, until)
        return '' if result['ok'] else result['error']

    @Slot(str, 'QVariant', str, str, bool, str, str, str, str, str, str, result='QVariantMap')
    def saveEventSeries(self, event_id, revision, day, title, all_day, start, end, details,
                        end_day, repeat, until):
        return self._call(self._store.save if self._store else None, event_id,
                          self._revision(revision), day, title, all_day, start, end, details,
                          end_day, repeat, until)

    @Slot(str, 'QVariant', result='QVariantMap')
    def removeEvent(self, event_id, revision):
        return self._call(self._store.remove if self._store else None, event_id, self._revision(revision))

    def close_store(self):
        self._backup.close()
        if self._store is not None:
            self._store.close()
            self._store = None
