import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.task_store import TaskStore, checklist_items


class TasksTests(unittest.TestCase):
    def test_optional_planned_date_validation(self):
        from apps.native.task_store import valid_task_date
        for value in ('', '0001-01-01', '2000-02-29', '2024-02-29', '9999-12-31'):
            self.assertTrue(valid_task_date(value), value)
        for value in ('0000-01-01', '1900-02-29', '2100-02-29', '2025-02-29',
                      '2024-02-30', '2024-2-29', '2024/02/29', '２０２４-０２-２９',
                      '2024-02-29\n', None, True, 1):
            self.assertFalse(valid_task_date(value), value)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'private/tasks.sqlite3'
        self.store = TaskStore(self.path)
        self.addCleanup(self.store.close)

    def add(self, title='작업', project='', planned='', checklist=''):
        return self.store.save('', 0, title, project, planned, '메모', checklist)

    def view(self, mode, project='', query=''):
        return self.store.view('2026-12-07', mode, project, query)

    def test_views_and_overdue(self):
        self.add('받은 편지함')
        self.add('오늘', '캐릭터', '2026-12-07')
        self.add('지연', '', '2026-12-06')
        self.add('예정', '캐릭터', '2026-12-08')
        self.assertEqual(self.view('all')['counts'], dict(inbox=1, today=2, upcoming=1, projects=2, done=0, all=4))
        self.assertEqual([r['title'] for r in self.view('today')['rows']], ['지연', '오늘'])
        self.assertEqual(len(self.view('projects', '캐릭터')['rows']), 2)
        self.assertEqual(len(self.view('projects', '다른')['rows']), 0)

    def test_checklist_and_search(self):
        self.add('모델링', '캐릭터', checklist='- [ ] UV\n- [x] 메시')
        row = self.view('all', query='캐릭터 uv')['rows'][0]
        self.assertEqual((row['checked'], row['total']), (1, 2))
        self.assertEqual(checklist_items(row['checklist'])[1]['title'], '메시')

    def test_view_projection_keeps_counts_order_and_search_payload(self):
        a = self.store.save('', 0, 'A', '', '', '한글 memo', '- [x] UV')
        b = self.store.save('', 0, 'B', 'Alpha', '2026-12-07', 'memo', '- [ ] UV')
        c = self.store.save('', 0, 'C', 'alpha', '2026-12-08', '', '')
        d = self.store.save('', 0, 'D', 'Alpha', '2026-12-06', '', '')
        self.store.set_done(d, 1, True)
        counts = dict(inbox=1, today=1, upcoming=1, projects=2, done=1, all=3)
        projects = [{'name': 'Alpha', 'count': 1}, {'name': 'alpha', 'count': 1}]
        for mode, project, expected in (
            ('inbox', '', [a]), ('today', '', [b]), ('upcoming', '', [c]),
            ('projects', '', [b, c]), ('projects', 'Alpha', [b]),
            ('projects', 'alpha', [c]), ('projects', 'missing', []),
            ('done', '', [d]), ('all', '', [a, b, c]),
        ):
            with self.subTest(mode=mode, project=project):
                result = self.view(mode, project)
                self.assertEqual([row['id'] for row in result['rows']], expected)
                self.assertEqual(result['counts'], counts)
                self.assertEqual(result['projects'], projects)
        result = self.view('all', query='한글 uv')
        self.assertEqual(result['counts'], counts)
        self.assertEqual(result['rows'][0]['id'], a)
        self.assertEqual(result['rows'][0]['details'], '한글 memo')
        self.assertEqual(result['rows'][0]['checked'], 1)
        self.assertEqual(result['rows'][0]['total'], 1)


    def test_metadata_only_search_skips_normalizing_large_body(self):
        from apps.native.task_store import search_key
        body = ('긴 설명 cafe\u0301 한 ' * 100)[:2000]
        task = self.store.save('', 0, 'Blender 캐릭터', '모델링', '', body, '- [x] UV')
        with patch('apps.native.task_store.search_key', wraps=search_key) as normalize:
            result = self.view('all', query='blender 모델링')
            self.assertEqual([row['id'] for row in result['rows']], [task])
            self.assertEqual(result['rows'][0]['details'], body)
            self.assertEqual(result['rows'][0]['checked'], 1)
            self.assertFalse(any(body in call.args[0] for call in normalize.call_args_list))
        with patch('apps.native.task_store.search_key', wraps=search_key) as normalize:
            result = self.view('all', query='blender café uv')
            self.assertEqual([row['id'] for row in result['rows']], [task])
            self.assertTrue(any(body in call.args[0] for call in normalize.call_args_list))

    def test_search_split_preserves_normalized_terms_and_malformed_rows(self):
        from apps.native.task_store import search_key
        fixtures = [
            ('Blender', '한', 'cafe\u0301', '- [ ] 메시'),
            ('Straße', 'ﬁle', '\u0301 alpha', '- [x] UV'),
            ('한글', '', '\u0345 ß café', ''),
            ('a', 'b', 'c', '- [ ] d'),
        ]
        ids = []
        for title, project, details, checklist in fixtures:
            ids.append(self.store.save('', 0, title, project, '', details, checklist))
        reference = self.view('all')['rows']
        for query in ('', 'STRASSE', '한 café', 'alpha uv', '한', 'ﬁle', 'a b c d',
                      'ab', 'bc', 'ss', '\u0301', 'ι', 'cafe\u0301', '메시 blender'):
            terms = search_key(query).split()
            expected = [row['id'] for row in reference if all(term in search_key(' '.join(
                row[k] for k in ('title','project','details','checklist'))) for term in terms)]
            self.assertEqual([row['id'] for row in self.view('all', query=query)['rows']], expected, query)
        self.store.db.execute('UPDATE tasks SET details=? WHERE id=?', (sqlite3.Binary(b'invalid'), ids[0]))
        with self.assertRaisesRegex(ValueError, 'invalid-content'):
            self.view('all', query='blender')

    def test_view_keeps_limit_even_if_group_is_empty(self):
        self.add('A', 'Project')
        self.add('B', 'Project')
        with patch('apps.native.task_store.MAX_TASKS', 1):
            with self.assertRaisesRegex(ValueError, 'task-limit'):
                self.view('inbox')

    def test_completion_conflict_and_reopen(self):
        task = self.add()
        other = TaskStore(self.path)
        self.addCleanup(other.close)
        other.set_done(task, 1, True)
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.save(task, 1, '변경', '', '', '', '')
        self.assertEqual(self.view('done')['rows'][0]['revision'], 2)
        self.store.set_done(task, 2, False)
        self.assertEqual(self.view('inbox')['rows'][0]['revision'], 3)
        with self.assertRaisesRegex(ValueError, 'conflict'):
            other.remove(task, 2)
        self.store.remove(task, 3)
        self.assertFalse(self.view('all')['rows'])

    def test_terminal_revision_remains_removable_without_allowing_mutation(self):
        from apps.native.task_store import MAX_REVISION
        task = self.add()
        self.store.db.execute('UPDATE tasks SET revision=? WHERE id=?', (MAX_REVISION-1, task))
        self.store.set_done(task, MAX_REVISION-1, True)
        self.assertEqual(self.view('done')['rows'][0]['revision'], MAX_REVISION)
        for change in (
            lambda: self.store.save(task, MAX_REVISION, 'new', '', '', '', ''),
            lambda: self.store.set_done(task, MAX_REVISION, False),
            lambda: self.store.toggle_item(task, MAX_REVISION, 0),
            lambda: self.store.reschedule([(task, MAX_REVISION)], ''),
        ):
            with self.assertRaisesRegex(ValueError, 'invalid-revision'):
                change()
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.remove(task, MAX_REVISION-1)
        for invalid in (MAX_REVISION+1, True, 0):
            with self.assertRaisesRegex(ValueError, 'invalid-revision'):
                self.store.remove(task, invalid)
        self.store.remove(task, MAX_REVISION)
        self.assertEqual(self.view('done')['rows'], [])

    def test_row_byte_limit_preserves_maximal_unicode_and_rejects_corruption(self):
        from apps.native.task_store import MAX_TASK_ROW_BYTES
        checklist = '\n'.join('- [ ] ' + '😀' * 120 for _ in range(32))
        task = self.store.save('', 0, '😀' * 160, '😀' * 80, '2026-12-07',
                               '😀' * 2000, checklist)
        self.assertEqual(self.store.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), MAX_TASK_ROW_BYTES)
        self.assertEqual(self.view('all')['rows'][0]['checklist'], checklist)
        # A separate connection simulates a malformed, externally edited DB.
        with sqlite3.connect(self.path) as external:
            external.execute('UPDATE tasks SET details=CAST(zeroblob(?) AS TEXT) WHERE id=?',
                             (8 * 1024 * 1024, task))
        with self.assertRaises(sqlite3.DataError):
            self.view('all')
        with sqlite3.connect(self.path) as external:
            self.assertEqual(external.execute('SELECT length(CAST(details AS BLOB)) FROM tasks').fetchone()[0],
                             8 * 1024 * 1024)
            external.execute("UPDATE tasks SET details='repaired'")
        self.assertEqual(self.view('all')['rows'][0]['details'], 'repaired')

    def test_validation_and_limit(self):
        for args in [(' ',), ('x', '', '2026-02-30'), ('x', '', '', 'bad'), ('x', '', '', '- [ ] x\n'*33)]:
            with self.assertRaises(ValueError):
                self.add(*args)
        with patch('apps.native.task_store.MAX_TASKS', 1):
            self.add()
            with self.assertRaisesRegex(ValueError, 'task-limit'):
                self.add()
        self.assertEqual(len(self.view('all')['rows']), 1)

    def test_unsafe_storage(self):
        link = self.path.parent / 'link.sqlite3'
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            TaskStore(link)

class DailyWorkflowTests(unittest.TestCase):
    def test_batch_schedule_and_checklist_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / 'private/tasks.sqlite3')
            try:
                a = store.quick_add('A', '작업')
                b = store.save('', 0, 'B', '', '', '', '- [ ] 하나\n- [x] 둘')
                self.assertEqual(store.reschedule([(a, 1), (b, 1)], '2026-12-09'), 2)
                with self.assertRaisesRegex(ValueError, 'conflict'):
                    store.reschedule([(a, 2), (b, 1)], '2026-12-10')
                rows = store.view('2026-12-08', 'upcoming')['rows']
                self.assertEqual([r['planned'] for r in rows], ['2026-12-09'] * 2)
                store.toggle_item(b, 2, 0)
                row = next(r for r in store.view('2026-12-08', 'all')['rows'] if r['id'] == b)
                self.assertEqual(row['checked'], 2)
                self.assertEqual(row['revision'], 3)
                with self.assertRaisesRegex(ValueError, 'conflict'):
                    store.toggle_item(b, 2, 0)
                with self.assertRaises(ValueError):
                    store.reschedule([(a, 2), (a, 2)], '')
                self.assertEqual(store.view('2026-12-08', 'upcoming')['counts']['upcoming'], 2)
            finally:
                store.close()

    def test_batch_reschedule_preserves_noop_revision_and_uses_one_statement_per_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / 'private/tasks.sqlite3')
            try:
                a = store.quick_add('A', planned='2026-12-09')
                b = store.quick_add('B')
                trace = []
                store.db.set_trace_callback(trace.append)
                self.assertEqual(store.reschedule([(a, 1), (b, 1)], '2026-12-09'), 2)
                store.db.set_trace_callback(None)
                rows = {row['id']: row for row in store.view('2026-12-08', 'all')['rows']}
                self.assertEqual((rows[a]['revision'], rows[b]['revision']), (1, 2))
                self.assertEqual(sum(sql.startswith(('SELECT', 'UPDATE')) for sql in trace), 2)
            finally:
                store.close()

    def test_batch_conflict_rolls_back_prior_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / 'private/tasks.sqlite3')
            try:
                a = store.quick_add('A')
                b = store.quick_add('B')
                store.set_done(b, 1, True)
                for bad in ((b, 2), (b, 1), ('f' * 32, 1), (a, 1)):
                    with self.subTest(bad=bad), self.assertRaises(ValueError):
                        store.reschedule([(a, 1), bad], '2026-12-09')
                    row = store.view('2026-12-08', 'all')['rows'][0]
                    self.assertEqual((row['id'], row['revision'], row['planned']), (a, 1, ''))
                    self.assertFalse(store.db.in_transaction)
            finally:
                store.close()

    def test_batch_keeps_first_conflict_before_malformed_later_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / 'private/tasks.sqlite3')
            self.addCleanup(store.close)
            task = store.quick_add('active')
            with self.assertRaisesRegex(ValueError, '^conflict$'):
                store.reschedule([(task, 2), (task, True)], '2026-12-09')
            self.assertEqual(store.view('2026-12-08', 'all')['rows'][0]['planned'], '')


class PlanningInitializationTests(unittest.TestCase):
    def test_current_schema_can_open_during_reserved_writer_lock(self):
        import sqlite3
        from apps.native.calendar_core import CalendarStore

        for store_type, table in ((TaskStore, 'tasks'), (CalendarStore, 'events')):
            with self.subTest(table=table), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'private' / 'data.sqlite3'
                first = store_type(path)
                try:
                    # A RESERVED lock permits reads of committed state but
                    # not a second BEGIN IMMEDIATE.
                    with first.transaction():
                        first.db.execute('UPDATE ' + table + ' SET title=title')
                        second = store_type(path)
                        try:
                            self.assertFalse(second.db.in_transaction)
                            self.assertEqual(second.db.execute('SELECT count(*) FROM ' + table).fetchone()[0], 0)
                            with self.assertRaises(sqlite3.OperationalError):
                                with second.transaction():
                                    pass
                        finally:
                            second.close()
                finally:
                    first.close()

    def test_sqlite_like_wildcard_does_not_hide_foreign_schema(self):
        import sqlite3
        from apps.native.calendar_core import CalendarStore

        for store_type, table, version in ((TaskStore, 'tasks', 1), (CalendarStore, 'events', 2)):
            for initialized in (False, True):
                with self.subTest(table=table, initialized=initialized), tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / 'private' / 'data.sqlite3'
                    path.parent.mkdir(mode=0o700)
                    if initialized:
                        store_type(path).close()
                    db = sqlite3.connect(path)
                    path.chmod(0o600)
                    try:
                        db.execute('CREATE TABLE sqliteXforeign(value TEXT)')
                        db.execute("INSERT INTO sqliteXforeign VALUES ('preserve')")
                        db.commit()
                    finally:
                        db.close()
                    with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
                        store_type(path)
                    with sqlite3.connect(path) as check:
                        self.assertEqual(check.execute('PRAGMA user_version').fetchone()[0], version if initialized else 0)
                        self.assertEqual(check.execute('SELECT value FROM sqliteXforeign').fetchone()[0], 'preserve')
                        self.assertEqual(bool(check.execute('SELECT 1 FROM sqlite_master WHERE name=?', (table,)).fetchone()), initialized)

    def test_new_database_and_legacy_calendar_migration_preserve_records(self):
        import sqlite3
        from apps.native.calendar_core import CalendarStore, SCHEMA

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private' / 'calendar.sqlite3'
            path.parent.mkdir(mode=0o700)
            db = sqlite3.connect(path)
            path.chmod(0o600)
            db.execute(SCHEMA)
            db.execute('PRAGMA user_version=1')
            db.execute('INSERT INTO events VALUES (?,7,?,?,1,?,?,?)', ('a'*32, '2026-12-08', '원본', '', '', '메모'))
            db.commit()
            db.close()
            store = CalendarStore(path)
            try:
                row = store.view('2026-12-08', False)['events'][0]
                self.assertEqual((row['id'], row['revision'], row['title'], row['endDay'], row['repeat']),
                                 ('a'*32, 7, '원본', '2026-12-08', 'none'))
                self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 2)
            finally:
                store.close()
            task = TaskStore(path.with_name('tasks.sqlite3'))
            try:
                self.assertEqual(task.db.execute('PRAGMA user_version').fetchone()[0], 1)
                self.assertTrue(task.quick_add('새 작업'))
            finally:
                task.close()

    def test_creation_rechecks_after_another_connection_initializes(self):
        from contextlib import contextmanager
        import sqlite3
        from apps.native.calendar_core import CalendarStore, SCHEMA_V2
        from apps.native.task_store import SCHEMA

        for store_type, schema, version in ((TaskStore, SCHEMA, 1), (CalendarStore, SCHEMA_V2, 2)):
            with self.subTest(store=store_type.__name__), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'private' / 'data.sqlite3'
                original = store_type.transaction
                initialized = []

                @contextmanager
                def transaction(store, *, write=True):
                    if write and not initialized:
                        db = sqlite3.connect(path)
                        try:
                            db.execute(schema)
                            db.execute('PRAGMA user_version=' + str(version))
                            db.commit()
                        finally:
                            db.close()
                        initialized.append(True)
                    with original(store, write=write):
                        yield

                with patch.object(store_type, 'transaction', transaction):
                    store = store_type(path)
                try:
                    self.assertEqual(initialized, [True])
                    self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], version)
                    self.assertFalse(store.db.in_transaction)
                finally:
                    store.close()


class ChecklistGrammarTests(unittest.TestCase):
    def test_checklist_fixed_prefix_preserves_whitespace_and_boundaries(self):
        from apps.native.task_store import checklist_items
        self.assertEqual(checklist_items('  \r\n- [x]  한글 \t\u2028- [ ] Cafe\u0301\u0085'),
                         [{'done': True, 'title': '한글'}, {'done': False, 'title': 'Cafe\u0301'}])
        self.assertEqual(checklist_items('- [ ] ' + 'a' * 120), [{'done':False, 'title':'a'*120}])
        self.assertEqual(checklist_items('\n'.join(['- [x] a'] * 32)), [{'done': True, 'title': 'a'}]*32)
        for invalid in ('- [X] a', '- [x]a', '- [ ] ', '- [ ] \u2003',
                        '- [ ] ' + 'a'*121, '\n'.join(['- [ ] a']*33)):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, '^invalid-checklist$'):
                checklist_items(invalid)
        with self.assertRaisesRegex(ValueError, '^invalid-content$'):
            checklist_items('- [x] a\0')
        with self.assertRaises(UnicodeEncodeError):
            checklist_items('- [x] \ud800')

    def test_checklist_parser_matches_original_grammar_for_bmp(self):
        import re
        from apps.native.task_store import checklist_items, text
        def reference(value):
            lines = text(value,4096).splitlines()
            if len(lines)>32:
                raise ValueError('invalid-checklist')
            items=[]
            for line in lines:
                if not line.strip():
                    continue
                match=re.fullmatch(r'- \[([ x])\] (.{1,120})',line)
                if not match or not match[2].strip():
                    raise ValueError('invalid-checklist')
                items.append({'done':match[1]=='x','title':match[2].strip()})
            return items
        def capture(f, v):
            try:
                return 'ok', f(v)
            except ValueError as error:
                return type(error).__name__, str(error)
        for i in range(65536):
            c=chr(i)
            for value in ('- [x] '+c, '- [ ] a'+c+'b', c, '- ['+c+'] a'):
                self.assertEqual(capture(checklist_items,value),capture(reference,value),repr(value))
