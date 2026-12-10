"""Streaming, revision-preserving local backups for calendar and tasks."""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

from . import calendar_core as calendar, task_store as tasks
from .notes_files import publish_new_file
from .notes_store import NotesError

MAX_BYTES = 96 * 1024 * 1024
MAX_LINE = 64 * 1024
FORMAT = 'marshmallow-planning'
VERSION = 1
FIELDS = {
    'calendar': ('id', 'revision', 'day', 'title', 'allDay', 'start', 'end',
                 'details', 'endDay', 'repeat', 'repeatUntil'),
    'tasks': ('id', 'revision', 'title', 'project', 'planned', 'details', 'checklist', 'done'),
}
TABLES = {'calendar': 'events', 'tasks': 'tasks'}
STORES = {'calendar': calendar.CalendarStore, 'tasks': tasks.TaskStore}
DATA_PATHS = {'calendar': calendar.data_path, 'tasks': tasks.data_path}


class PlanningCancelled(RuntimeError):
    pass


def _cancel(event):
    if event is not None and event.is_set():
        raise PlanningCancelled('cancelled')


def _limit(kind):
    if kind == 'calendar':
        return calendar.MAX_EVENTS
    if kind == 'tasks':
        return tasks.MAX_TASKS
    raise ValueError('invalid-kind')


def _path(value):
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() != '.jsonl':
        raise ValueError('invalid-path')
    return path


def _validate(kind, row):
    fields = FIELDS[kind]
    if type(row) is not dict or set(row) != set(fields):
        raise ValueError('invalid-record')
    if (type(row['id']) is not str or not re.fullmatch(r'[0-9a-f]{32}', row['id'])
            or type(row['revision']) is not int or not 1 <= row['revision'] <= 2**53 - 1):
        raise ValueError('invalid-revision')
    if kind == 'calendar':
        if type(row['allDay']) is not int or row['allDay'] not in (0, 1):
            raise ValueError('invalid-record')
        all_day = bool(row['allDay'])
        content = calendar._content(row['day'], row['title'], all_day, row['start'],
                                    row['end'], row['details'])
        content += calendar._schedule(row['day'], all_day, row['endDay'],
                                      row['repeat'], row['repeatUntil'])
    else:
        if type(row['done']) is not int or row['done'] not in (0, 1):
            raise ValueError('invalid-record')
        title = tasks.text(row['title'], 160, True).strip()
        project = tasks.text(row['project'], 80, True).strip()
        if not title:
            raise ValueError('invalid-record')
        planned = tasks.civil(row['planned']) if row['planned'] else ''
        details = tasks.text(row['details'], 2000)
        items = tasks.checklist_items(row['checklist'])
        checklist = '\n'.join('- [' + ('x' if item['done'] else ' ') + '] ' + item['title']
                              for item in items)
        content = title, project, planned, details, checklist, row['done']
    values = tuple(row[field] for field in fields)
    # Require the canonical stored representation, never silently normalize
    # imported data or discard fields that were included in the backup.
    if values[2:] != content:
        raise ValueError('invalid-record')
    return values


def _header(kind):
    return dict(format=FORMAT, version=VERSION, app=kind)


def _encode(value):
    line = (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n').encode('utf-8')
    if len(line) > MAX_LINE:
        raise ValueError('backup-line-limit')
    return line


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate-key')
        value[key] = item
    return value


def _invalid_constant(_):
    raise ValueError('invalid-json')


def _record_integer(value):
    if len(value) > 19 + value.startswith('-'):
        raise ValueError('invalid-json')
    return int(value)


_RECORD_FIELDS = max(map(len, FIELDS.values()))
_JSON_SPACE = re.compile(r'[ \t\r\n]*').match
_SCALAR_DECODER = json.JSONDecoder(parse_int=_record_integer,
                                   parse_float=_invalid_constant,
                                   parse_constant=_invalid_constant)


def _decode(line):
    # The format permits only a flat object of scalar fields. Decode each
    # string/number with the standard decoder; never enter an array/object
    # value or materialize more than the largest supported record schema.
    try:
        text = line.decode('utf-8')
        # Raw counts are conservative: delimiters within strings may force
        # the scalar path but can never conceal structural delimiters.
        if (line.count(b'{') == 1 and b'[' not in line
                and line.count(b',') < _RECORD_FIELDS):
            result = json.loads(text, object_pairs_hook=_unique, parse_int=_record_integer,
                                parse_float=_invalid_constant, parse_constant=_invalid_constant)
            if not isinstance(result, dict):
                raise ValueError('invalid-record')
            return result
        pos = _JSON_SPACE(text, 0).end()
        if text[pos:pos+1] != '{':
            raise ValueError('invalid-record')
        pos = _JSON_SPACE(text, pos+1).end()
        result = {}
        if text[pos:pos+1] != '}':
            while True:
                if len(result) >= _RECORD_FIELDS or text[pos:pos+1] != '"':
                    raise ValueError('invalid-record')
                key, pos = _SCALAR_DECODER.raw_decode(text, pos)
                if key in result:
                    raise ValueError('duplicate-key')
                pos = _JSON_SPACE(text, pos).end()
                if text[pos:pos+1] != ':':
                    raise ValueError('invalid-record')
                pos = _JSON_SPACE(text, pos+1).end()
                if text[pos:pos+1] in ('{', '['):
                    raise ValueError('nested-record')
                value, pos = _SCALAR_DECODER.raw_decode(text, pos)
                result[key] = value
                pos = _JSON_SPACE(text, pos).end()
                if text[pos:pos+1] != ',':
                    break
                pos = _JSON_SPACE(text, pos+1).end()
        if text[pos:pos+1] != '}' or _JSON_SPACE(text, pos+1).end() != len(text):
            raise ValueError('invalid-record')
        return result
    except (ValueError, RecursionError) as error:
        raise ValueError('invalid-backup') from error


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def _open_backup(path):
    pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        before = os.fstat(pinned)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError('invalid-file')
        if not 0 < before.st_size <= MAX_BYTES:
            raise ValueError('backup-limit')
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                if _stamp(os.fstat(stream.fileno())) != _stamp(before):
                    raise ValueError('source-changed')
                yield stream
                if (stream.tell() != before.st_size
                        or _stamp(os.fstat(stream.fileno())) != _stamp(before)
                        or _stamp(os.lstat(path)) != _stamp(before)):
                    raise ValueError('source-changed')
        finally:
            os.close(fd)
    finally:
        os.close(pinned)


def inspect_backup(kind, path, *, on_row=None, cancel=None):
    """Validate every record and checksum; never opens a database itself."""
    limit = _limit(kind)
    path = _path(path)
    seen = set()
    digest = hashlib.sha256()
    total = 0
    count = 0
    with _open_backup(path) as stream:
        def line():
            nonlocal total
            _cancel(cancel)
            raw = stream.readline(MAX_LINE + 1)
            total += len(raw)
            if not raw or len(raw) > MAX_LINE or not raw.endswith(b'\n') or total > MAX_BYTES:
                raise ValueError('invalid-backup')
            return raw

        header = line()
        value = _decode(header)
        if (type(value) is not dict or value != _header(kind)
                or type(value.get('version')) is not int):
            raise ValueError('invalid-header')
        digest.update(header)
        while True:
            raw = line()
            value = _decode(raw)
            if type(value) is dict and set(value) == {'count', 'sha256'}:
                if (type(value['count']) is not int or value['count'] != count
                        or type(value['sha256']) is not str
                        or value['sha256'] != digest.hexdigest()
                        or stream.read(1)):
                    raise ValueError('invalid-checksum-or-count')
                break
            row = _validate(kind, value)
            if count >= limit or row[0] in seen:
                raise ValueError('backup-record-limit-or-duplicate')
            seen.add(row[0])
            count += 1
            digest.update(raw)
            if on_row is not None:
                on_row(row)
        _cancel(cancel)
    return dict(count=count, sha256=digest.hexdigest())


def scan_backup(kind, path, *, on_row=None, cancel=None):
    return inspect_backup(kind, path, on_row=on_row, cancel=cancel)['count']


def export_backup(kind, store, path, *, cancel=None):
    """One SELECT snapshot; bounded streaming, private no-replace output."""
    limit = _limit(kind)
    path = _path(path)
    digest = hashlib.sha256()
    total = 0
    count = 0
    store._storage.check()

    def before_publish():
        _cancel(cancel)
        store._storage.check()

    with publish_new_file(path, before_publish=before_publish,
                          before_link=lambda: _cancel(cancel)) as stream:
        def write(value, hashed=True):
            nonlocal total
            _cancel(cancel)
            raw = _encode(value)
            total += len(raw)
            if total > MAX_BYTES:
                raise ValueError('backup-limit')
            if hashed:
                digest.update(raw)
            stream.write(raw)

        write(_header(kind))
        sql = 'SELECT ' + ','.join(FIELDS[kind]) + ' FROM ' + TABLES[kind] + ' ORDER BY id LIMIT ?'
        with closing(store.db.execute(sql, (limit + 1,))) as cursor:
            for record in cursor:
                if count >= limit:
                    raise ValueError('backup-record-limit')
                row = dict(record)
                _validate(kind, row)
                write(row)
                count += 1
        write(dict(count=count, sha256=digest.hexdigest()), hashed=False)
    return count


def restore_backup(kind, store, path, *, cancel=None, expected=None):
    """Validate before taking the writer lock, then atomically insert missing IDs."""
    limit = _limit(kind)
    table = TABLES[kind]
    path = _path(path)
    before = _stamp(os.lstat(path))
    # inspect_backup enforces the record, line and byte limits before each
    # callback. Retain only canonical tuples, never the raw JSON or a second
    # copy of each record. No destination write lock during source I/O.
    rows = []
    inspected = inspect_backup(kind, path, on_row=rows.append, cancel=cancel)
    if expected is not None and inspected != expected:
        raise ValueError('preview-changed')
    _cancel(cancel)
    if _stamp(os.lstat(path)) != before:
        raise ValueError('source-changed')
    with store.transaction():
        existing = {row[0] for row in store.db.execute(
            'SELECT id FROM ' + table + ' LIMIT ?', (limit + 1,))}
        if len(existing) > limit:
            raise ValueError('store-limit')
        placeholders = ','.join('?' for _ in FIELDS[kind])
        sql = 'INSERT INTO ' + table + ' (' + ','.join(FIELDS[kind]) + ') VALUES (' + placeholders + ')'
        # Compare the entire canonical record under the same writer lock.
        # SQL checks only colliding IDs and returns no large text payload.
        same_sql = ('SELECT 1 FROM ' + table + ' WHERE id=? AND '
                    + ' AND '.join(field + ' IS ?' for field in FIELDS[kind][1:]))
        added = 0
        skipped = 0
        conflicts = 0
        def missing_rows():
            nonlocal added, skipped, conflicts
            for row in rows:
                _cancel(cancel)
                if row[0] in existing:
                    skipped += 1
                    if store.db.execute(same_sql, row).fetchone() is None:
                        conflicts += 1
                    continue
                if len(existing) >= limit:
                    raise ValueError('store-limit')
                # executemany consumes the next row only after executing
                # this one. Keep the cancellation/capacity checks per row,
                # without creating and discarding a Python cursor per INSERT.
                yield row
                existing.add(row[0])
                added += 1

        store.db.executemany(sql, missing_rows())
        if _stamp(os.lstat(path)) != before:
            raise ValueError('source-changed')
        _cancel(cancel)
    return dict(added=added, skipped=skipped, conflicts=conflicts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('export', 'inspect', 'restore'))
    parser.add_argument('app', choices=tuple(FIELDS))
    parser.add_argument('path')
    parser.add_argument('--merge', action='store_true', help='explicitly approve non-replacing restore')
    args = parser.parse_args(argv)
    if args.merge != (args.action == 'restore'):
        parser.error('restore에는 --merge가 필요하며 다른 작업에는 사용할 수 없습니다.')
    path = Path(args.path).absolute()
    from .native_package import installed_bundle_guard
    try:
        with installed_bundle_guard(Path(__file__).resolve().parents[2]):
            if args.action == 'inspect':
                result = inspect_backup(args.app, path)
            else:
                if os.getuid() == 0 or os.getuid() != os.geteuid():
                    raise ValueError('데스크톱 사용자로 실행하세요.')
                data = DATA_PATHS[args.app]()
                if args.action == 'export' and not data.exists():
                    raise ValueError('저장된 데이터가 없습니다.')
                if args.action == 'restore':
                    # Reject invalid files before even creating an empty store.
                    expected = inspect_backup(args.app, path)
                with closing(STORES[args.app](data)) as store:
                    if args.action == 'export':
                        result = dict(count=export_backup(args.app, store, path))
                    else:
                        result = restore_backup(args.app, store, path, expected=expected)
        print(json.dumps(dict(app=args.app, **result), ensure_ascii=False))
        return 0
    except (OSError, ValueError, sqlite3.Error, PlanningCancelled) as error:
        if isinstance(error, NotesError) and error.code == 'export-sync-failed':
            print('파일은 공개됐지만 저장 완료를 확인하지 못했습니다. 저장 위치를 확인하세요.', file=sys.stderr)
        else:
            print('백업 작업 실패: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
