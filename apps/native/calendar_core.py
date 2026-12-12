"""Local civil-date calendar and transactional, revisioned event storage."""
import calendar
from contextlib import contextmanager
from datetime import date, timedelta
import os
from pathlib import Path
import re
import sqlite3
import uuid
import unicodedata

from .notes_store import PrivateStorageIdentity

MIN_DATE = date(1900, 1, 1)
MAX_DATE = date(2100, 12, 31)
MAX_EVENTS = 2000
MAX_REVISION = 2**53 - 1
# IDs, title, details, three dates, two times and repeat, plus SQLite
# record/sort-key overhead. Refuse overlarge stored rows before decoding.
MAX_EVENT_ROW_BYTES = 4 * (32 + 120 + 2000 + 30 + 10 + 7) + 1024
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


def step_date(value, amount, weekly, preferred_day=None):
    day = civil(value)
    if type(amount) is not int or amount not in (-1, 1) or type(weekly) is not bool:
        raise ValueError('invalid-step')
    if preferred_day is not None and (type(preferred_day) is not int or not 1 <= preferred_day <= 31):
        raise ValueError('invalid-step')
    if weekly:
        target = day + timedelta(days=7 * amount)
    else:
        month = day.year * 12 + day.month - 1 + amount
        year, zero_month = divmod(month, 12)
        target = date(year, zero_month + 1, min(preferred_day or day.day, calendar.monthrange(year, zero_month + 1)[1]))
    return min(MAX_DATE, max(MIN_DATE, target)).isoformat()


def shift_day(value, amount):
    day = civil(value)
    if type(amount) is not int or amount not in (-7, -1, 1, 7):
        raise ValueError('invalid-step')
    return min(MAX_DATE, max(MIN_DATE, day + timedelta(days=amount))).isoformat()


def step_month(value, amount, preferred_day):
    """Navigate months while retaining the explicitly selected day of month."""
    day = civil(value)
    if (type(amount) is not int or amount not in (-1, 1)
            or type(preferred_day) is not int or not 1 <= preferred_day <= 31):
        raise ValueError('invalid-step')
    month = day.year * 12 + day.month - 1 + amount
    year, zero_month = divmod(month, 12)
    if not MIN_DATE.year <= year <= MAX_DATE.year:
        return value
    target_month = zero_month + 1
    return date(year, target_month, min(preferred_day, calendar.monthrange(year, target_month)[1])).isoformat()


def view_days(value, weekly):
    selected = civil(value)
    if type(weekly) is not bool:
        raise ValueError('invalid-view')
    anchor = selected if weekly else selected.replace(day=1)
    first = anchor - timedelta(days=anchor.weekday())
    days = [first + timedelta(days=i) for i in range(7 if weekly else 42)]
    return [{'iso': d.isoformat(), 'number': d.day, 'inMonth': d.month == selected.month,
             'allowed': MIN_DATE <= d <= MAX_DATE} for d in days]


def _text(value, limit, single=False, *, decoded=False):
    if type(value) is not str or len(value) > limit or '\0' in value or (single and ('\r' in value or '\n' in value)):
        raise ValueError('invalid-content')
    if not decoded:
        value.encode('utf-8')
    return value


def _id_revision(event_id, revision, *, advance=True):
    if (type(event_id) is not str or not re.fullmatch(r'[0-9a-f]{32}', event_id)
            or type(revision) is not int or not 1 <= revision <= MAX_REVISION - int(advance)):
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


def event_content(day, title, all_day, start, end, details, end_day='', repeat='none', until=''):
    """Canonical event validation, without touching a database or revision."""
    return _content(day, title, all_day, start, end, details) + _schedule(
        day, all_day, end_day, repeat, until)


def occurs_on(first, last, repeat, target):
    """Civil dates, inclusive bounds; monthly skips absent calendar dates."""
    if not first <= target <= last:
        return False
    if repeat in ('none', 'daily'):
        return True
    if repeat == 'weekly':
        return (target - first).days % 7 == 0
    return repeat == 'monthly' and target.day == first.day


_QUICK_DATE = re.compile(
    r'(오늘|내일|모레|[0-9]{4}-[0-9]{2}-[0-9]{2}|'
    r'(?:(이번|다음)\s*주\s*)?([월화수목금토일])요일)\s+(.+)')
_QUICK_MONTH_DAY = re.compile(
    r'(?:(?P<year>[0-9]{4})년\s*)?(?P<month>[0-9]{1,2})월\s*'
    r'(?P<day>[0-9]{1,2})일\s+(?P<rest>.+)')
_QUICK_CLOCK = re.compile(r'(?:(오전|오후)\s*([0-9]{1,2})시(?:\s*([0-9]{1,2})분)?|([0-9]{1,2}):([0-9]{2}))')
_QUICK_RANGE = re.compile(r'\s*[-–~〜～]\s*')


def _quick_minutes(clock):
    period, hour, minute, h24, m24 = clock.groups()
    if period:
        h, m = int(hour), int(minute or '0')
        if not 1 <= h <= 12:
            raise ValueError('invalid-time')
        h = h % 12 + (12 if period == '오후' else 0)
    else:
        h, m = int(h24), int(m24)
    if not 0 <= h < 24 or not 0 <= m < 60:
        raise ValueError('invalid-time')
    return h * 60 + m


def _quick_month_day(base, year, month, day):
    month, day = int(month), int(day)
    try:
        # A leap-year reference rejects impossible month/day pairs without
        # treating February 29 as invalid just because this year is not leap.
        date(2000, month, day)
        if year is not None:
            return civil(f'{year}-{month:02}-{day:02}')
    except ValueError as error:
        raise ValueError('invalid-date') from error
    for candidate_year in range(base.year, MAX_DATE.year + 1):
        try:
            candidate = date(candidate_year, month, day)
        except ValueError:
            continue  # Only February 29 can be missing after validation.
        if base <= candidate <= MAX_DATE:
            return candidate
    raise ValueError('invalid-date')


def parse_quick_event(value, today):
    """Resolve a civil date and optional same-day time range; never write.

    Bare weekdays and month/day dates include today; explicit weeks start
    on Monday, like the grid. An explicit year never rolls forward.
    """
    base = civil(today)
    value = _text(value, 256, True).strip()
    match = _QUICK_DATE.fullmatch(value)
    if match:
        day, week, weekday, rest = match.groups()
        offset = {'오늘': 0, '내일': 1, '모레': 2}
        if weekday:
            delta = '월화수목금토일'.index(weekday) - base.weekday()
            if week == '다음':
                delta += 7
            elif week is None:
                delta %= 7
            day = (base + timedelta(days=delta)).isoformat()
        elif day in offset:
            day = (base + timedelta(days=offset[day])).isoformat()
        else:
            day = civil(day).isoformat()
    else:
        match = _QUICK_MONTH_DAY.fullmatch(value)
        if not match:
            raise ValueError('quick-format')
        day = _quick_month_day(base, match['year'], match['month'], match['day']).isoformat()
        rest = match['rest']
    civil(day)
    clock = _QUICK_CLOCK.match(rest)
    if clock:
        first = _quick_minutes(clock)
        tail = rest[clock.end():]
        separator = _QUICK_RANGE.match(tail)
        if separator:
            tail = tail[separator.end():]
            last_clock = _QUICK_CLOCK.match(tail)
            if not last_clock:
                raise ValueError('quick-format')
            last = _quick_minutes(last_clock)
            tail = tail[last_clock.end():]
        else:
            last = first + 60
        # A missing title or malformed range must not become an all-day
        # event, or be silently interpreted as part of a default-duration title.
        if not tail or not tail[0].isspace() or not tail.strip() or _QUICK_RANGE.match(tail):
            raise ValueError('quick-format')
        if not first < last < 1440:
            raise ValueError('invalid-time')
        title = tail.strip()
        start, finish = f'{first//60:02}:{first%60:02}', f'{last//60:02}:{last%60:02}'
        all_day = False
    else:
        if re.match(r'(오전|오후|\d{1,2}[:시])', rest):
            raise ValueError('quick-format')
        title, start, finish, all_day = rest, '', '', True
    day, title, all_day_int, start, finish, details = _content(day, title, all_day, start, finish, '')
    return dict(day=day, title=title, allDay=bool(all_day_int), start=start, end=finish,
                details=details, endDay=day, repeat='none', repeatUntil='')


class CalendarStore:
    def __init__(self, path):
        self._storage = PrivateStorageIdentity(path)
        self.path = self._storage.path
        self.db = sqlite3.connect(self.path, timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self._storage.check()
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_EVENT_ROW_BYTES)
            self.db.execute('PRAGMA trusted_schema=OFF')
            # Verify current schemas under a read lock. Only creation or
            # migration needs a writer, and its decision must be rechecked
            # after the read transaction has been released.
            for write in (False, True):
                with self.transaction(write=write):
                    version = self.db.execute('PRAGMA user_version').fetchone()[0]
                    objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 2").fetchall()
                    def matches(schema):
                        return (len(objects) == 1 and objects[0]['type'] == 'table'
                                and objects[0]['name'] == 'events'
                                and ' '.join((objects[0]['sql'] or '').split()) == ' '.join(schema.split()))
                    if version == 2 and matches(SCHEMA_V2):
                        break
                    if version == 0 and not objects:
                        if write:
                            self.db.execute(SCHEMA_V2)
                            self.db.execute('PRAGMA user_version=2')
                    elif version == 1 and matches(SCHEMA):
                        if write:
                            self.db.execute('ALTER TABLE events RENAME TO events_v1')
                            self.db.execute(SCHEMA_V2)
                            self.db.execute("INSERT INTO events SELECT *,day,'none','' FROM events_v1")
                            self.db.execute('DROP TABLE events_v1')
                            self.db.execute('PRAGMA user_version=2')
                    else:
                        raise ValueError('unsupported-schema')
        except BaseException:
            self.db.close()
            raise

    @contextmanager
    def transaction(self, *, write=True):
        self._storage.check()
        self.db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield
            self._storage.check()
            self.db.execute('COMMIT')
            self._storage.check()
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def close(self):
        self.db.close()

    def save(self, event_id, revision, day, title, all_day, start, end, details,
             end_day='', repeat='none', until=''):
        content = event_content(day, title, all_day, start, end, details, end_day, repeat, until)
        with self.transaction():
            if event_id == '' and type(revision) is int and revision == 0:
                if self.db.execute('SELECT count(*) FROM events').fetchone()[0] >= MAX_EVENTS:
                    raise ValueError('event-limit')
                event_id = uuid.uuid4().hex
                self.db.execute('INSERT INTO events VALUES (?,1,?,?,?,?,?,?,?,?,?)', (event_id, *content))
            else:
                _id_revision(event_id, revision)
                changed = self.db.execute(
                    'UPDATE events SET revision=revision+1,day=?,title=?,allDay=?,start=?,end=?,details=?,endDay=?,repeat=?,repeatUntil=? '
                    'WHERE id=? AND revision=? AND (day,title,allDay,start,end,details,endDay,repeat,repeatUntil) '
                    'IS NOT (?,?,?,?,?,?,?,?,?)', (*content, event_id, revision, *content)).rowcount
                # A zero-row UPDATE can be a no-op or a stale/deleted row.
                # Distinguish them under the same writer transaction.
                if not changed and self.db.execute(
                        'SELECT 1 FROM events WHERE id=? AND revision=?', (event_id, revision)).fetchone() is None:
                    raise ValueError('conflict')
        return event_id

    def remove(self, event_id, revision):
        _id_revision(event_id, revision, advance=False)
        with self.transaction():
            if self.db.execute('DELETE FROM events WHERE id=? AND revision=?', (event_id, revision)).rowcount != 1:
                raise ValueError('conflict')

    @staticmethod
    def _validate_view_row(row):
        # SQLite affinity/CHECK do not guarantee safe Python/QML values.
        # Check observed records before normalization, counting or publication.
        _id_revision(row['id'], row['revision'], advance=False)
        if type(row['allDay']) is not int or row['allDay'] not in (0, 1):
            raise ValueError('invalid-record')
        for field, limit in (('day', 10), ('endDay', 10), ('repeatUntil', 10),
                             ('title', 120), ('start', 5), ('end', 5), ('repeat', 7)):
            _text(row[field], limit, True, decoded=True)
        _text(row['details'], 2000, decoded=True)
        if row['repeat'] not in ('none', 'daily', 'weekly', 'monthly'):
            raise ValueError('invalid-record')

    def search(self, query):
        self._storage.check()
        query = _text(query, 120, True)
        def normalize(value):
            return value.casefold() if value.isascii() else unicodedata.normalize('NFC', value).casefold()
        terms = normalize(query).split()
        if not terms:
            return []
        result = []
        for count, row in enumerate(self.db.execute(
                'SELECT * FROM events ORDER BY day,start,title,id LIMIT ?', (MAX_EVENTS + 1,)), 1):
            if count > MAX_EVENTS:
                raise ValueError('event-limit')
            self._validate_view_row(row)
            # Terms contain no whitespace, so they cannot cross the spaces
            # between fields. Preserve the original NFC + casefold semantics.
            title_day = normalize(row['title'] + ' ' + row['day'])
            details = row['details']
            if len(terms) == 1:
                term = terms[0]
                if term not in title_day and term not in normalize(details):
                    continue
            else:
                missing = [term for term in terms if term not in title_day]
                if missing:
                    body = normalize(details)
                    if not all(term in body for term in missing):
                        continue
            row = dict(row)
            row['allDay'] = bool(row['allDay'])
            result.append(row)
        self._storage.check()
        return result

    def view(self, value, weekly):
        self._storage.check()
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
        # A view is one database observation. Reuse only successfully parsed
        # civil dates within it; never cache across edits or snapshots.
        parsed_dates = {}

        def parsed(value):
            if type(value) is not str:
                return civil(value)
            result = parsed_dates.get(value)
            if result is None:
                result = parsed_dates[value] = civil(value)
            return result

        for row in rows:
            self._validate_view_row(row)
            row['allDay'] = bool(row['allDay'])
            repeat = row['repeat']
            schedules.append((row, parsed(row['day']),
                              parsed(row['endDay'] if repeat == 'none' else row['repeatUntil']), repeat))
        if not weekly:
            # Month counts need not test every event against every day. Use
            # range increments for continuous events and step weekly events.
            grid_start = date.fromisoformat(first)
            selected = civil(value)
            deltas = [0] * (len(days) + 1)
            monthly_indices = None
            for row, start, end, repeat in schedules:
                offset = (start - grid_start).days
                lo = max(0, offset)
                hi = min(len(days) - 1, (end - grid_start).days)
                if lo > hi:
                    continue
                if repeat in ('none', 'daily'):
                    deltas[lo] += 1
                    deltas[hi + 1] -= 1
                elif repeat in ('weekly', 'monthly'):
                    if repeat == 'weekly':
                        indices = range(lo + (offset - lo) % 7, hi + 1, 7)
                    else:
                        # A 42-day grid contains at most two cells for a
                        # day-of-month. Build this index only if needed.
                        if monthly_indices is None:
                            monthly_indices = [[] for _ in range(32)]
                            for i, day in enumerate(days):
                                monthly_indices[day['number']].append(i)
                        indices = (i for i in monthly_indices[start.day] if lo <= i <= hi)
                    for i in indices:
                        deltas[i] += 1
                        deltas[i + 1] -= 1
                if occurs_on(start, end, repeat, selected):
                    agenda.append(dict(row, occurrenceDay=value))
            count = 0
            for i, day in enumerate(days):
                count += deltas[i]
                day['count'] = count if day['allowed'] else 0
            # At most one occurrence per original event on the selected day.
            self._storage.check()
            return {'days': days, 'events': agenda, 'limited': False, 'label': value[:7]}
        # A week contains at most one occurrence of a weekly or monthly
        # event. Convert each schedule into one inclusive day-index range.
        # Count all occurrences, but materialize only the bounded agenda.
        grid_start = date.fromisoformat(first)
        day_indices = {day['number']: i for i, day in enumerate(days)}
        deltas = [0] * 8
        ranges = []
        for row, start, end, repeat in schedules:
            offset = (start - grid_start).days
            lo = max(0, offset)
            hi = min(6, (end - grid_start).days)
            if repeat == 'weekly':
                at = offset % 7
                if not lo <= at <= hi:
                    continue
                lo = hi = at
            elif repeat == 'monthly':
                at = day_indices.get(start.day, -1)
                if not lo <= at <= hi:
                    continue
                lo = hi = at
            elif repeat not in ('none', 'daily'):
                continue
            if lo > hi:
                continue
            deltas[lo] += 1
            deltas[hi + 1] -= 1
            ranges.append((row, lo, hi))
        count = 0
        for i, day in enumerate(days):
            count += deltas[i]
            day['count'] = count if day['allowed'] else 0
            if not day['count']:
                continue
            remaining = MAX_EVENTS - len(agenda)
            if day['count'] > remaining:
                limited = True
            if remaining <= 0:
                continue
            # SQL order within each date and chronological order across
            # dates remain unchanged, including where the agenda is cut.
            for row, lo, hi in ranges:
                if lo <= i <= hi:
                    agenda.append(dict(row, occurrenceDay=day['iso']))
                    remaining -= 1
                    if not remaining:
                        break
        self._storage.check()
        return {'days': days, 'events': agenda, 'limited': limited,
                'label': first + ' ~ ' + last if weekly else value[:7]}
