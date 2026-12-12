"""Private local task planner; separate from shell task settings."""
from contextlib import contextmanager
from datetime import date
import os
from pathlib import Path
import re
import sqlite3
import uuid
from .notes_store import PrivateStorageIdentity, search_key

MAX_TASKS = 2000
MAX_REVISION = 2**53 - 1
# Worst-case UTF-8 payload plus SQLite record/sort-key overhead. Bound a
# malformed database row before materializing its text in Python.
MAX_TASK_ROW_BYTES = 4 * (32 + 160 + 80 + 10 + 2000 + 4096) + 1024
SCHEMA = '''CREATE TABLE tasks (
    id TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL CHECK(revision>=1),
    title TEXT NOT NULL, project TEXT NOT NULL, planned TEXT NOT NULL,
    details TEXT NOT NULL, checklist TEXT NOT NULL,
    done INTEGER NOT NULL CHECK(done IN (0,1))
)'''


def data_path():
    configured = os.environ.get('XDG_DATA_HOME', '')
    root = Path(configured) if configured and Path(configured).is_absolute() else Path.home() / '.local/share'
    return root / 'marshmallow' / 'tasks' / 'tasks.sqlite3'


def civil(value):
    if type(value) is not str or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('invalid-date')
    return date.fromisoformat(value).isoformat()


def valid_task_date(value):
    """Validate the optional planned date without changing any task."""
    if value == '':
        return True
    try:
        civil(value)
        return True
    except ValueError:
        return False


def text(value, limit, single=False, *, decoded=False):
    if type(value) is not str or len(value) > limit or '\0' in value or (single and ('\r' in value or '\n' in value)):
        raise ValueError('invalid-content')
    if not decoded:
        value.encode('utf-8')
    return value


def checklist_items(value):
    value = text(value, 4096)
    lines = value.splitlines()
    if len(lines) > 32:
        raise ValueError('invalid-checklist')
    items = []
    for line in lines:
        if 7 <= len(line) <= 126 and line.startswith(('- [ ] ', '- [x] ')):
            title = line[6:].strip()
            if title:
                items.append({'done': line[3] == 'x', 'title': title})
                continue
        elif not line.strip():
            continue
        raise ValueError('invalid-checklist')
    return items


def identity(task_id, revision, *, advance=True):
    if type(task_id) is not str or not re.fullmatch(r'[0-9a-f]{32}', task_id) or type(revision) is not int or not 1 <= revision <= MAX_REVISION - int(advance):
        raise ValueError('invalid-revision')


class TaskStore:
    def __init__(self, path):
        self._storage = PrivateStorageIdentity(path)
        self.path = self._storage.path
        self.db = sqlite3.connect(self.path, timeout=0.2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self._storage.check()
            self.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_TASK_ROW_BYTES)
            self.db.execute('PRAGMA trusted_schema=OFF')
            # A current database needs only a consistent read snapshot. Do
            # not compete with another window's writer just to open it.
            # If creation is needed, release the read transaction and recheck
            # under the writer lock; another connection may have created it.
            for write in (False, True):
                with self.transaction(write=write):
                    version = self.db.execute('PRAGMA user_version').fetchone()[0]
                    objects = self.db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 2").fetchall()
                    if (version == 1 and len(objects) == 1 and objects[0]['type'] == 'table' and objects[0]['name'] == 'tasks'
                            and ' '.join((objects[0]['sql'] or '').split()) == ' '.join(SCHEMA.split())):
                        break
                    if version != 0 or objects:
                        raise ValueError('unsupported-schema')
                    if write:
                        self.db.execute(SCHEMA)
                        self.db.execute('PRAGMA user_version=1')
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

    def save(self, task_id, revision, title, project, planned, details, checklist):
        title, project = text(title, 160, True).strip(), text(project, 80, True).strip()
        if not title:
            raise ValueError('invalid-content')
        planned = civil(planned) if planned else ''
        details = text(details, 2000)
        items = checklist_items(checklist)
        checklist = '\n'.join('- [' + ('x' if item['done'] else ' ') + '] ' + item['title'] for item in items)
        content = title, project, planned, details, checklist
        with self.transaction():
            if task_id == '' and type(revision) is int and revision == 0:
                if self.db.execute('SELECT count(*) FROM tasks').fetchone()[0] >= MAX_TASKS:
                    raise ValueError('task-limit')
                task_id = uuid.uuid4().hex
                self.db.execute('INSERT INTO tasks VALUES (?,1,?,?,?,?,?,0)', (task_id, *content))
            else:
                identity(task_id, revision)
                changed = self.db.execute(
                    'UPDATE tasks SET revision=revision+1,title=?,project=?,planned=?,details=?,checklist=? '
                    'WHERE id=? AND revision=? AND (title,project,planned,details,checklist) IS NOT (?,?,?,?,?)',
                    (*content, task_id, revision, *content)).rowcount
                # A zero-row UPDATE can be a no-op or a stale/deleted row.
                # Distinguish them under the same writer transaction.
                if not changed and self.db.execute(
                        'SELECT 1 FROM tasks WHERE id=? AND revision=?', (task_id, revision)).fetchone() is None:
                    raise ValueError('conflict')
        return task_id

    def set_done(self, task_id, revision, done):
        identity(task_id, revision)
        if type(done) is not bool:
            raise ValueError('invalid-content')
        with self.transaction():
            if self.db.execute('UPDATE tasks SET done=?,revision=revision+1 WHERE id=? AND revision=?', (int(done), task_id, revision)).rowcount != 1:
                raise ValueError('conflict')

    def remove(self, task_id, revision):
        identity(task_id, revision, advance=False)
        with self.transaction():
            if self.db.execute('DELETE FROM tasks WHERE id=? AND revision=?', (task_id, revision)).rowcount != 1:
                raise ValueError('conflict')

    def reschedule(self, expected, planned):
        planned = civil(planned) if planned else ''
        if not 0 < len(expected) <= MAX_TASKS:
            raise ValueError('invalid-content')
        seen = set()
        params = []
        validation_error = None
        try:
            for task_id, revision in expected:
                identity(task_id, revision)
                if task_id in seen:
                    raise ValueError('invalid-content')
                seen.add(task_id)
                params.append((planned, planned, task_id, revision))
        except (TypeError, ValueError) as error:
            # A conflict in the valid prefix takes precedence over this error.
            validation_error = error
        with self.transaction():
            # A no-op still matches its approved revision but does not advance it.
            # The aggregate rowcount detects every missing, stale or done task.
            changed = self.db.executemany(
                'UPDATE tasks SET revision=revision+(planned<>?),planned=? '
                'WHERE id=? AND revision=? AND done=0', params).rowcount
            if changed != len(params):
                raise ValueError('conflict')
            if validation_error is not None:
                raise validation_error
        return len(params)

    def quick_add(self, title, project='', planned=''):
        return self.save('', 0, title, project, planned, '', '')

    def toggle_item(self, task_id, revision, index):
        identity(task_id, revision)
        if type(index) is not int or index < 0:
            raise ValueError('invalid-checklist')
        with self.transaction():
            row = self.db.execute('SELECT checklist FROM tasks WHERE id=? AND revision=?',
                                  (task_id, revision)).fetchone()
            if row is None:
                raise ValueError('conflict')
            items = checklist_items(row['checklist'])
            if index >= len(items):
                raise ValueError('invalid-checklist')
            items[index]['done'] = not items[index]['done']
            value = '\n'.join('- [' + ('x' if item['done'] else ' ') + '] ' + item['title'] for item in items)
            self.db.execute('UPDATE tasks SET checklist=?,revision=revision+1 WHERE id=? AND revision=?',
                            (value, task_id, revision))
        return True

    def view(self, today, mode, project='', query=''):
        self._storage.check()
        today = civil(today)
        if mode not in ('inbox', 'today', 'upcoming', 'projects', 'done', 'all'):
            raise ValueError('invalid-view')
        project = text(project, 80, True)
        terms = search_key(text(query, 120, True)).split()
        # Counts and project order still cover the complete bounded snapshot.
        # Only the selected group needs the potentially large memo/checklist
        # payload. Keep both projections in one SQLite statement/snapshot.
        condition, params = {
            'inbox': ("done=0 AND planned='' AND project=''", ()),
            'today': ("done=0 AND planned<>'' AND planned<=?", (today,)),
            'upcoming': ("done=0 AND planned>?", (today,)),
            'projects': ("done=0 AND project<>'' AND (?='' OR project=?)", (project, project)),
            'done': ('done=1', ()),
            'all': ('done=0', ()),
        }[mode]
        rows = self.db.execute(
            'SELECT id,revision,title,project,planned,done, '
            f'CASE WHEN {condition} THEN details END AS details, '
            f'CASE WHEN {condition} THEN checklist END AS checklist '
            'FROM tasks ORDER BY planned,title,id LIMIT ?', (*params, *params, MAX_TASKS + 1)).fetchall()
        if len(rows) > MAX_TASKS:
            raise ValueError('task-limit')
        counts = dict(inbox=0, today=0, upcoming=0, projects=0, done=0, all=0)
        projects = {}
        visible = []
        # Only this snapshot owns the cache. Repeated template text can share
        # normalization without keeping any data across edits or queries.
        body_cache = {}
        for row in rows:
            # Metadata also supplies counts for unselected groups. Validate
            # it before comparing dates, sorting projects or exposing IDs.
            identity(row['id'], row['revision'], advance=False)
            if type(row['done']) is not int or row['done'] not in (0, 1):
                raise ValueError('invalid-record')
            title = text(row['title'], 160, True, decoded=True)
            row_project = text(row['project'], 80, True, decoded=True)
            planned = text(row['planned'], 10, True, decoded=True)
            if planned:
                civil(planned)
            done = bool(row['done'])
            if done:
                counts['done'] += 1
            else:
                counts['all'] += 1
                if row_project:
                    counts['projects'] += 1
                    projects[row_project] = projects.get(row_project, 0) + 1
                if not planned and not row_project:
                    counts['inbox'] += 1
                if planned:
                    counts['today' if planned <= today else 'upcoming'] += 1
            if row['details'] is None:
                continue
            details = text(row['details'], 2000, decoded=True)
            checklist = text(row['checklist'], 4096, decoded=True)
            if terms:
                metadata = search_key(title + ' ' + row_project)
                missing = [term for term in terms if term not in metadata]
                if missing:
                    if len(details) + len(checklist) >= 256 and not (details.isascii() and checklist.isascii()):
                        key = (details, checklist)
                        body = body_cache.get(key)
                        if body is None:
                            body = search_key(details + ' ' + checklist)
                            if len(body_cache) >= 16:
                                del body_cache[next(iter(body_cache))]
                            body_cache[key] = body
                    else:
                        body = search_key(details + ' ' + checklist)
                    if not all(term in body for term in missing):
                        continue
            row = dict(row)
            row['done'] = done
            items = checklist_items(row['checklist'])
            row['items'] = items
            row['checked'] = sum(item['done'] for item in items)
            row['total'] = len(items)
            visible.append(row)
        self._storage.check()
        return {'rows': visible, 'counts': counts, 'projects': [{'name': name, 'count': count} for name, count in sorted(projects.items(), key=lambda pair: search_key(pair[0]))]}
