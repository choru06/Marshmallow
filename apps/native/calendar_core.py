"""Local civil-date calendar and transactional, revisioned event storage."""
import calendar
from contextlib import contextmanager
from datetime import date, timedelta
import os
from pathlib import Path
import re
import sqlite3
import uuid

from .notes_store import private_path

MIN_DATE = date(1900, 1, 1)
MAX_DATE = date(2100, 12, 31)
MAX_EVENTS = 2000
MAX_REVISION = 2**53 - 1
SCHEMA = '''CREATE TABLE events (
    id TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL CHECK(revision>=1),
    day TEXT NOT NULL, title TEXT NOT NULL CHECK(length(title)<=120),
    allDay INTEGER NOT NULL CHECK(allDay IN (0,1)), start TEXT NOT NULL,
    end TEXT NOT NULL, details TEXT NOT NULL CHECK(length(details)<=2000)
)'''

SCHEMA_V2 = SCHEMA[:-2].rstrip() + ''',
    endDay TEXT NOT NULL, repeat TEXT NOT NULL CHECK(repeat IN ('none','daily','weekly','monthly')),
    repeatUntil TEXT NOT NULL
)'''

def data_path():
    configured = os.environ.get('XDG_DATA_HOME', '')
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'calendar' / 'events.sqlite3'


def civil(value):
    if type(value) is not str or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('invalid-date')
    result = date.fromisoformat(value)
    if not MIN_DATE <= result <= MAX_DATE:
        raise ValueError('invalid-date')
    return result


def step_date(value, amount, weekly):
    day = civil(value)
    if type(amount) is not int or amount not in (-1, 1) or type(weekly) is not bool:
        raise ValueError('invalid-step')
    if weekly:
        target = day + timedelta(days=7 * amount)
    else:
        month = day.year * 12 + day.month - 1 + amount
        year, zero_month = divmod(month, 12)
        target = date(year, zero_month + 1, min(day.day, calendar.monthrange(year, zero_month + 1)[1]))
    return min(MAX_DATE, max(MIN_DATE, target)).isoformat()


def view_days(value, weekly):
    selected = civil(value)
    if type(weekly) is not bool:
        raise ValueError('invalid-view')
    anchor = selected if weekly else selected.replace(day=1)
    first = anchor - timedelta(days=anchor.weekday())
    days = [first + timedelta(days=i) for i in range(7 if weekly else 42)]
    return [{'iso': d.isoformat(), 'number': d.day, 'inMonth': d.month == selected.month,
             'allowed': MIN_DATE <= d <= MAX_DATE} for d in days]


def _text(value, limit, single=False):
    if type(value) is not str or len(value) > limit or '\0' in value or (single and any(c in value for c in '\r\n')):
        raise ValueError('invalid-content')
    value.encode('utf-8')
    return value


def _id_revision(event_id, revision):
    if (type(event_id) is not str or not re.fullmatch(r'[0-9a-f]{32}', event_id)
            or type(revision) is not int or not 1 <= revision < MAX_REVISION):
        raise ValueError('invalid-revision')


def _content(day, title, all_day, start, end, details):
    civil(day)
    title = _text(title, 120, True).strip()
    details = _text(details, 2000)
    if not title or type(all_day) is not bool:
        raise ValueError('invalid-content')
    if all_day:
        start = end = ''
    elif not all(type(v) is str and re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', v) for v in (start, end)) or start >= end:
        raise ValueError('invalid-time')
    return day, title, int(all_day), start, end, details


def _schedule(day, all_day, end_day, repeat, until):
    first = civil(day)
    last = civil(end_day or day)
    if last < first or (last != first and not all_day):
        raise ValueError('invalid-span')
    if repeat not in ('none', 'daily', 'weekly', 'monthly'):
        raise ValueError('invalid-repeat')
    if repeat == 'none':
        until = ''
    elif first != last or not until or civil(until) < first:
        raise ValueError('invalid-repeat')
    return last.isoformat(), repeat, until


def occurs_on(first, last, repeat, target):
    """Civil dates, inclusive bounds; monthly skips absent calendar dates."""
    if not first <= target <= last:
        return False
    if repeat in ('none', 'daily'):
        return True
    if repeat == 'weekly':
        return (target - first).days % 7 == 0
    return repeat == 'monthly' and target.day == first.day


class CalendarStore:
    def __init__(self, path):
        self.path = private_path(path)
        self.db = sqlite3.connect(self.path, timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute('PRAGMA trusted_schema=OFF')
            with self.transaction():
                version = self.db.execute('PRAGMA user_version').fetchone()[0]
                objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                def matches(schema):
                    return (len(objects) == 1 and objects[0]['type'] == 'table'
                            and objects[0]['name'] == 'events'
                            and ' '.join((objects[0]['sql'] or '').split()) == ' '.join(schema.split()))
                if version == 0 and not objects:
                    self.db.execute(SCHEMA_V2)
                    self.db.execute('PRAGMA user_version=2')
                elif version == 1 and matches(SCHEMA):
                    self.db.execute('ALTER TABLE events RENAME TO events_v1')
                    self.db.execute(SCHEMA_V2)
                    self.db.execute("INSERT INTO events SELECT *,day,'none','' FROM events_v1")
                    self.db.execute('DROP TABLE events_v1')
                    self.db.execute('PRAGMA user_version=2')
                elif version != 2 or not matches(SCHEMA_V2):
                    raise ValueError('unsupported-schema')
        except BaseException:
            self.db.close()
            raise

    @contextmanager
    def transaction(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def close(self):
        self.db.close()

    def save(self, event_id, revision, day, title, all_day, start, end, details,
             end_day='', repeat='none', until=''):
        content = _content(day, title, all_day, start, end, details)
        content += _schedule(day, all_day, end_day, repeat, until)
        with self.transaction():
            if event_id == '' and type(revision) is int and revision == 0:
                if self.db.execute('SELECT count(*) FROM events').fetchone()[0] >= MAX_EVENTS:
                    raise ValueError('event-limit')
                event_id = uuid.uuid4().hex
                self.db.execute('INSERT INTO events VALUES (?,1,?,?,?,?,?,?,?,?,?)', (event_id, *content))
            else:
                _id_revision(event_id, revision)
                changed = self.db.execute('UPDATE events SET revision=revision+1,day=?,title=?,allDay=?,start=?,end=?,details=?,endDay=?,repeat=?,repeatUntil=? WHERE id=? AND revision=?',
                                          (*content, event_id, revision)).rowcount
                if changed != 1:
                    raise ValueError('conflict')
        return event_id

    def remove(self, event_id, revision):
        _id_revision(event_id, revision)
        with self.transaction():
            if self.db.execute('DELETE FROM events WHERE id=? AND revision=?', (event_id, revision)).rowcount != 1:
                raise ValueError('conflict')

    def view(self, value, weekly):
        days = view_days(value, weekly)
        first, last = days[0]['iso'], days[-1]['iso']
        rows = [dict(row) for row in self.db.execute(
            "SELECT * FROM events WHERE day <= ? AND (endDay >= ? OR repeatUntil >= ?) "
            "ORDER BY allDay DESC,start,title,id LIMIT ?", (last, first, first, MAX_EVENTS + 1))]
        if len(rows) > MAX_EVENTS:
            raise ValueError('event-limit')
        agenda = []
        limited = False
        schedules = []
        for row in rows:
            row['allDay'] = bool(row['allDay'])
            repeat = row['repeat']
            schedules.append((row, civil(row['day']),
                              civil(row['endDay'] if repeat == 'none' else row['repeatUntil']), repeat))
        for day in days:
            target = date.fromisoformat(day['iso'])
            day['count'] = 0
            if not day['allowed']:
                continue
            for row, start, end, repeat in schedules:
                if not occurs_on(start, end, repeat, target):
                    continue
                day['count'] += 1
                if weekly or day['iso'] == value:
                    if len(agenda) < MAX_EVENTS:
                        agenda.append(dict(row, occurrenceDay=day['iso']))
                    else:
                        limited = True
        return {'days': days, 'events': agenda, 'limited': limited,
                'label': first + ' ~ ' + last if weekly else value[:7]}
