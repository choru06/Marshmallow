import base64
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.sax.saxutils import quoteattr

spec = importlib.util.spec_from_file_location('recent_files', Path(__file__).resolve().parents[1] / 'companion-shell/recent_files.py')
recent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recent)


class RecentFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / 'recently-used.xbel'

    def file(self, name, mode=0o600):
        path = self.root / name
        path.write_text('data')
        path.chmod(mode)
        return path

    def bookmark(self, uri, when='2026-12-04T12:00:00Z', extra=''):
        return '<bookmark href=' + quoteattr(uri) + ' visited=' + quoteattr(when) + '>' + extra + '</bookmark>'

    def write(self, *rows):
        self.db.write_text('<xbel xmlns:b="http://www.freedesktop.org/standards/desktop-bookmarks">' + ''.join(rows) + '</xbel>')

    def test_exact_name_skips_stem_and_noninitial_search_skips_recovery(self):
        from unittest.mock import patch
        class Exact:
            name = 'Ｃａｆｅ\u0301.blend'

            @property
            def stem(self):
                raise AssertionError('exact name does not need a stem')

        terms = recent.search_terms('CAFÉ.blend')
        self.assertEqual(recent.search_rank(Exact(), terms, ' '.join(terms)), 0)
        a = self.file('블렌더.blend')
        b = self.file('other.txt')
        self.write(self.bookmark(a.as_uri()), self.bookmark(b.as_uri()))
        with patch.object(recent, '_initial_rank', wraps=recent._initial_rank) as fallback, \
                patch.object(recent, 'initial_terms', wraps=recent.initial_terms) as plan:
            self.assertEqual(recent.search_recent(self.db, 'missing'), [])
            self.assertEqual(fallback.call_count, 0)
            self.assertEqual(plan.call_count, 0)
            self.assertEqual([row['name'] for row in recent.search_recent(self.db, 'ㅂㄹㄷ')], [a.name])
            self.assertGreater(fallback.call_count, 0)
            self.assertEqual(plan.call_count, 1)

    def test_order_dedup_and_original_unicode(self):
        a = self.file('한글 #.blend')
        b = self.file('b.txt')
        self.write(self.bookmark(a.as_uri(), '2026-12-01T12:00:00Z'), self.bookmark(b.as_uri()),
                   self.bookmark(a.as_uri(), '2026-12-05T00:00:00Z'))
        rows = recent.list_recent(self.db)
        self.assertEqual([r['name'] for r in rows], [a.name, b.name])
        self.assertEqual(len(rows[0]['id']), 64)
        self.assertNotIn('uri', rows[0])
        self.assertEqual(recent.resolve(self.db, rows[0]['id'], 'file'), a.as_uri())
        self.assertEqual(recent.resolve(self.db, rows[0]['id'], 'folder'), self.root.as_uri())

    def test_private_remote_missing_and_nonregular_are_ignored(self):
        a = self.file('private.txt')
        b = self.file('public.txt')
        link = self.root / 'link.txt'
        link.symlink_to(b)
        self.write(self.bookmark(a.as_uri(), extra='<info><metadata><b:private/></metadata></info>'),
                   self.bookmark('https://example.org/a'), self.bookmark('file://remote/tmp/a'),
                   self.bookmark((self.root / 'missing').as_uri()), self.bookmark(self.root.as_uri()),
                   self.bookmark(link.as_uri()), self.bookmark(b.as_uri()))
        self.assertEqual([r['name'] for r in recent.list_recent(self.db)], [b.name])

    def test_executable_and_launcher_only_offer_folder(self):
        a = self.file('script.sh', 0o700)
        b = self.file('launcher.desktop')
        self.write(self.bookmark(a.as_uri()), self.bookmark(b.as_uri()))
        for row in recent.list_recent(self.db):
            self.assertFalse(row['canOpen'])
            with self.assertRaises(recent.RecentError):
                recent.resolve(self.db, row['id'], 'file')
            self.assertEqual(recent.resolve(self.db, row['id'], 'folder'), self.root.as_uri())

    def test_removed_record_and_changed_file_are_revalidated(self):
        a = self.file('a.txt')
        self.write(self.bookmark(a.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        a.chmod(0o700)
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, key, 'file')
        self.write()
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, key, 'folder')

    def test_missing_database_empty_and_bad_database_error(self):
        self.assertEqual(recent.list_recent(self.db), [])
        for raw in ('<xbel', '<!DOCTYPE xbel [<!ENTITY x "x">]><xbel/>', '<other/>', 'x' * (recent.MAX_BYTES + 1)):
            self.db.write_text(raw)
            with self.assertRaises(recent.RecentError):
                recent.list_recent(self.db)

    def test_invalid_uri_and_id(self):
        for uri in ('file:///tmp/bad%00name', 'file:///tmp/bad%ZZ', 'file:relative', 'file:///tmp/a?b', 'file:///tmp/a#b'):
            self.assertIsNone(recent.local_path(uri))
        # Every bidi control, including the implicit marks LRM, RLM and ALM.
        for mark in ('%E2%80%8E', '%E2%80%8F', '%D8%9C', '%E2%80%AE', '%E2%81%A6'):
            self.assertIsNone(recent.local_path(f'file:///tmp/a{mark}b.txt'), mark)
        self.assertEqual(recent.local_path('file:///tmp/%ED%95%9C%EA%B8%80.txt'), Path('/tmp/한글.txt'))
        for key in ('--help', 'a' * 63, 'A' * 64):
            with self.assertRaises(recent.RecentError):
                recent.resolve(self.db, key, 'file')

    def test_limit_and_relative_data_home(self):
        rows = [self.bookmark(self.file(f'{i}.txt').as_uri()) for i in range(35)]
        self.write(*rows)
        self.assertEqual(len(recent.list_recent(self.db)), 20)
        self.assertEqual(recent.database({'HOME': str(self.root), 'XDG_DATA_HOME': 'relative'}), self.root / '.local/share/recently-used.xbel')
        self.assertEqual(recent.database({'HOME': str(self.root), 'XDG_DATA_HOME': str(self.root)}), self.db)

    def test_search_finds_older_records_before_applying_limit(self):
        target = self.file('Blender 한글 ＰＲＯＪＥＣＴ.blend')
        newer = [self.bookmark(self.file(f'new-{i}.txt').as_uri()) for i in range(25)]
        self.write(*newer, self.bookmark(target.as_uri(), '2026-11-01T00:00:00Z'))
        self.assertNotIn(target.name, [r['name'] for r in recent.list_recent(self.db)])
        rows = recent.search_recent(self.db, 'project 한글 blender')
        self.assertEqual([r['name'] for r in rows], [target.name])
        self.assertEqual(recent.resolve(self.db, rows[0]['id'], 'file', 'project 한글 blender'), target.as_uri())
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, rows[0]['id'], 'file', 'other')

    def test_search_preserves_privacy_and_open_policy(self):
        folder = self.root / '공방'
        folder.mkdir()
        document = folder / 'model.blend'
        document.write_text('data')
        script = self.file('model.sh', 0o700)
        private = self.file('model-private.txt')
        self.write(self.bookmark(private.as_uri()), self.bookmark(private.as_uri(), extra='<info><metadata><b:private/></metadata></info>'),
                   self.bookmark(script.as_uri()), self.bookmark(document.as_uri()),
                   self.bookmark('file://remote/tmp/model.blend'), self.bookmark((folder / 'model-missing.blend').as_uri()))
        rows = recent.search_recent(self.db, '공방 model')
        self.assertEqual([r['name'] for r in rows], [document.name])
        rows = recent.search_recent(self.db, 'model')
        self.assertEqual({r['name'] for r in rows}, {document.name, script.name})
        script_row = next(r for r in rows if r['name'] == script.name)
        self.assertFalse(script_row['canOpen'])
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, script_row['id'], 'file', 'model')
        self.assertEqual(recent.resolve(self.db, script_row['id'], 'folder', 'model'), self.root.as_uri())
        document.unlink()
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, next(r['id'] for r in rows if r['name'] == document.name), 'file', 'model')

    def test_search_is_bounded_literal_and_requires_nonempty_query(self):
        rows = [self.bookmark(self.file(f'project-{i}.txt').as_uri()) for i in range(35)]
        special = self.file('a[1].txt')
        self.write(*rows, self.bookmark(special.as_uri()))
        self.assertEqual(len(recent.search_recent(self.db, 'project')), 20)
        self.assertEqual([r['name'] for r in recent.search_recent(self.db, '[1]')], [special.name])
        self.assertEqual(recent.search_recent(self.db, '.*'), [])
        for query in ('', '  ', 'x' * 121, 'x\x00', None):
            with self.assertRaises(recent.RecentError):
                recent.search_recent(self.db, query)

    def test_private_duplicate_wins(self):
        a = self.file('private.txt')
        self.write(self.bookmark(a.as_uri()), self.bookmark(a.as_uri(), extra='<info><metadata><b:private/></metadata></info>'))
        self.assertEqual(recent.list_recent(self.db), [])


    def test_properties_exact_size_mtime_and_no_file_read(self):
        from unittest.mock import patch
        a = self.file('한글 #.blend')
        a.write_bytes(b'x' * 1537)
        os.utime(a, ns=(1600000000123456789, 1700000000123456789))
        self.write(self.bookmark(a.as_uri()))
        row = recent.list_recent(self.db)[0]
        self.assertEqual(set(row), {'id', 'name', 'folder', 'canOpen'})
        original_open = os.open
        def only_database(path, *args, **kwargs):
            self.assertEqual(Path(path), self.db)
            return original_open(path, *args, **kwargs)
        with patch.object(os, 'open', side_effect=only_database), patch.object(Path, 'open', side_effect=AssertionError('file content read')):
            self.assertEqual(recent.properties(self.db, row['id']), {
                'id': row['id'], 'sizeBytes': '1537', 'modifiedMs': 1700000000123})
        a.write_bytes(b'')
        self.assertEqual(recent.properties(self.db, row['id'])['sizeBytes'], '0')

    def test_properties_revalidates_private_removed_and_nonregular_targets(self):
        a = self.file('script.sh', 0o700)
        self.write(self.bookmark(a.as_uri()))
        row = recent.list_recent(self.db)[0]
        key = row['id']
        self.assertFalse(row['canOpen'])
        self.assertEqual(recent.properties(self.db, key)['sizeBytes'], '4')
        self.write(self.bookmark(a.as_uri(), extra='<private/>'))
        with self.assertRaises(recent.RecentError):
            recent.properties(self.db, key)
        self.write()
        with self.assertRaises(recent.RecentError):
            recent.properties(self.db, key)
        self.write(self.bookmark(a.as_uri()))
        a.unlink()
        a.symlink_to(self.file('other.txt'))
        with self.assertRaises(recent.RecentError):
            recent.properties(self.db, key)
        a.unlink()
        os.mkfifo(a)
        with self.assertRaises(recent.RecentError):
            recent.properties(self.db, key)

    def test_properties_cli_validates_id_and_recent_limit(self):
        from unittest.mock import patch
        a = self.file('old.txt')
        self.write(self.bookmark(a.as_uri(), '2020-01-01T00:00:00Z'))
        key = recent.list_recent(self.db)[0]['id']
        with patch.dict(os.environ, {'XDG_DATA_HOME': str(self.root)}):
            self.assertEqual(recent.main(['properties', key])['id'], key)
            with self.assertRaises(recent.RecentError):
                recent.main(['properties', '/tmp/a.txt'])
            self.write(self.bookmark(a.as_uri(), '2020-01-01T00:00:00Z'),
                       *(self.bookmark(self.file(f'{i}.txt').as_uri()) for i in range(20)))
            with self.assertRaises(recent.RecentError):
                recent.main(['properties', key])


    def test_list_properties_opt_in_preserves_recent_order_and_metadata(self):
        from unittest.mock import patch
        newer = self.file('new.txt')
        older = self.file('old.sh', 0o700)
        newer.write_bytes(b'')
        older.write_bytes(b'x' * 1025)
        os.utime(newer, ns=(1700000000000000000, 1700000000000000000))
        os.utime(older, ns=(1800000000000000000, 1800000000000000000))
        self.write(self.bookmark(newer.as_uri(), '2026-12-05T00:00:00Z'),
                   self.bookmark(older.as_uri(), '2026-12-01T00:00:00Z'))
        plain = recent.list_recent(self.db)
        original_open = os.open
        def only_database(path, *args, **kwargs):
            self.assertEqual(Path(path), self.db)
            return original_open(path, *args, **kwargs)
        with patch.dict(os.environ, {'XDG_DATA_HOME': str(self.root)}), \
             patch.object(os, 'open', side_effect=only_database), \
             patch.object(Path, 'open', side_effect=AssertionError('file content read')):
            enriched = recent.main(['list-properties'])['rows']
            self.assertEqual(recent.main(['list'])['rows'], plain)
        self.assertEqual(enriched, [dict(plain[0], sizeBytes='0', modifiedMs=1700000000000),
                                    dict(plain[1], sizeBytes='1025', modifiedMs=1800000000000)])
        self.assertFalse(enriched[1]['canOpen'])
        self.assertEqual(recent.properties(self.db, plain[1]['id'])['sizeBytes'], '1025')

    def test_list_properties_keeps_privacy_and_recent_limit(self):
        from unittest.mock import patch
        private = self.file('private.txt')
        public = [self.file(f'{i:02}.txt') for i in range(25)]
        link = self.root / 'link.txt'
        link.symlink_to(public[0])
        self.write(self.bookmark(private.as_uri()), self.bookmark(private.as_uri(), extra='<private/>'),
                   self.bookmark(link.as_uri()), self.bookmark((self.root / 'missing').as_uri()),
                   self.bookmark('https://example.invalid/remote'),
                   *(self.bookmark(path.as_uri()) for path in public))
        with patch.dict(os.environ, {'XDG_DATA_HOME': str(self.root)}):
            rows = recent.main(['list-properties'])['rows']
            self.assertEqual(len(rows), recent.LIMIT)
            self.assertEqual([row['name'] for row in rows], [path.name for path in public[:20]])
            self.assertEqual([row['id'] for row in rows], [row['id'] for row in recent.list_recent(self.db)])
            with self.assertRaises(recent.RecentError):
                recent.main(['list-properties', '/tmp/anything'])


    def test_search_prioritizes_filename_before_limit_and_resolves_same_order(self):
        exact = self.file('Project.blend')
        stem = self.file('Project.blend1')
        prefix = self.file('project-final.blend')
        substring = self.file('my project.blend')
        folder = self.root / 'project'
        folder.mkdir()
        unrelated = [self.file(f'project/document-{i:02}.txt') for i in range(25)]
        old = '2026-11-01T00:00:00Z'
        self.write(*(self.bookmark(path.as_uri()) for path in unrelated),
                   self.bookmark(substring.as_uri(), old), self.bookmark(prefix.as_uri(), old),
                   self.bookmark(stem.as_uri(), old), self.bookmark(exact.as_uri(), old))
        self.assertNotIn(exact.name, [row['name'] for row in recent.list_recent(self.db)])
        rows = recent.search_recent(self.db, 'ＰＲＯＪＥＣＴ')
        self.assertEqual(len(rows), recent.LIMIT)
        self.assertEqual([row['name'] for row in rows[:4]],
                         [exact.name, stem.name, prefix.name, substring.name])
        for row, target in zip(rows[:4], (exact, stem, prefix, substring)):
            self.assertEqual(recent.resolve(self.db, row['id'], 'file', 'ＰＲＯＪＥＣＴ'), target.as_uri())
        self.assertEqual(recent.search_recent(self.db, 'project.blend')[0]['name'], exact.name)

    def test_search_ranking_preserves_recency_privacy_and_original_spelling(self):
        older = self.file('Cafe\u0301 한글.txt')
        newer = self.file('CAFÉ 한글.md')
        partial = self.file('한글 café draft.txt')
        private = self.file('café 한글.pdf')
        missing = self.root / 'café 한글.docx'
        old = '2026-11-01T00:00:00Z'
        self.write(self.bookmark(older.as_uri(), old), self.bookmark(newer.as_uri()),
                   self.bookmark(partial.as_uri()), self.bookmark(private.as_uri()),
                   self.bookmark(private.as_uri(), extra='<private/>'), self.bookmark(missing.as_uri()))
        rows = recent.search_recent(self.db, 'ＣＡＦÉ   한글')
        self.assertEqual([row['name'] for row in rows], [newer.name, older.name, partial.name])
        self.assertEqual(recent.resolve(self.db, rows[1]['id'], 'file', 'ＣＡＦÉ   한글'), older.as_uri())
        self.assertEqual({row['name'] for row in recent.search_recent(self.db, '한글 café')},
                         {older.name, newer.name, partial.name})

    def test_search_exact_filename_beats_newer_extension_and_prefix_matches(self):
        exact = self.file('report.pdf')
        backup = self.file('report.pdf.bak')
        prefix = self.file('report.pdf-old.txt')
        self.write(self.bookmark(exact.as_uri(), '2026-11-01T00:00:00Z'),
                   self.bookmark(backup.as_uri()), self.bookmark(prefix.as_uri()))
        self.assertEqual([row['name'] for row in recent.search_recent(self.db, 'report.pdf')],
                         [exact.name, backup.name, prefix.name])


    def test_preview_text_is_explicit_plain_and_bounded(self):
        target = self.file('한글.md')
        body = '<img src="https://example.invalid/a">\r\n안녕하세요'
        target.write_bytes(body.encode('utf-8'))
        self.write(self.bookmark(target.as_uri()))
        row = recent.list_recent(self.db)[0]
        self.assertNotIn('text', row)
        self.assertEqual(recent.preview(self.db, row['id']), {
            'id': row['id'], 'kind': 'text', 'text': body.replace('\r\n', '\n'), 'truncated': False})
        target.write_text('가' * 4000, encoding='utf-8')
        result = recent.preview(self.db, row['id'])
        self.assertTrue(result['truncated'])
        self.assertLessEqual(len(result['text']), 2048)
        self.assertTrue(result['text'].startswith('가'))
        target.write_text('line\n' * 100, encoding='utf-8')
        result = recent.preview(self.db, row['id'])
        self.assertTrue(result['truncated'])
        self.assertLessEqual(len(result['text'].splitlines()), 24)

    def test_preview_rejects_binary_executable_private_and_stale(self):
        target = self.file('document.txt')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        for raw in (b'hello\0world', b'\xff\xff', b'hello\x1bworld'):
            target.write_bytes(raw)
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)
        target.write_text('safe')
        target.chmod(0o700)
        with self.assertRaises(recent.RecentError):
            recent.preview(self.db, key)
        target.chmod(0o600)
        self.write(self.bookmark(target.as_uri()), self.bookmark(target.as_uri(), extra='<private/>'))
        with self.assertRaises(recent.RecentError):
            recent.preview(self.db, key)
        self.write(self.bookmark(target.as_uri()))
        target.unlink()
        target.symlink_to(self.file('different.txt'))
        with self.assertRaises(recent.RecentError):
            recent.preview(self.db, key)
        target.unlink()
        os.mkfifo(target)
        with self.assertRaises(recent.RecentError):
            recent.preview(self.db, key)

    def test_preview_discards_content_when_provider_changes_during_render(self):
        from unittest.mock import patch
        target = self.file('private-transition.txt')
        target.write_text('preview fixture')
        public = self.bookmark(target.as_uri())
        private = self.bookmark(target.as_uri(), extra='<private/>')
        self.write(public)
        key = recent.list_recent(self.db)[0]['id']
        original = recent.text_preview
        for change in ('rewrite', 'replace', 'remove'):
            with self.subTest(change=change):
                self.write(public)

                def render(stream):
                    value = original(stream)
                    if change == 'rewrite':
                        self.write(private)
                    elif change == 'replace':
                        replacement = self.db.with_suffix('.replacement')
                        replacement.write_text('<xbel>' + private + '</xbel>', encoding='utf-8')
                        replacement.replace(self.db)
                    else:
                        self.db.unlink()
                    return value

                with patch.object(recent, 'text_preview', side_effect=render):
                    with self.assertRaisesRegex(recent.RecentError, '최근 파일 기록이 변경'):
                        recent.preview(self.db, key)
                self.assertEqual(recent.list_recent(self.db), [])
        self.write(public)
        self.assertEqual(recent.preview(self.db, key)['text'], 'preview fixture')

    def test_preview_rejects_unsupported_and_invalid_keys(self):
        target = self.file('document.blend')
        self.write(self.bookmark(target.as_uri()))
        for key in (recent.list_recent(self.db)[0]['id'], str(target), 'a' * 64):
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)

    @staticmethod
    def sample_pdf():
        # Two different page sizes make accidentally rendering page 2 detectable.
        objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
                   b'<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
                   b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 5 0 R >>',
                   b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 800 400] /Contents 5 0 R >>',
                   b'<< /Length 0 >>\nstream\nendstream']
        data = b'%PDF-1.4\n'
        offsets = []
        for index, obj in enumerate(objects, 1):
            offsets.append(len(data))
            data += f'{index} 0 obj\n'.encode() + obj + b'\nendobj\n'
        xref = len(data)
        data += b'xref\n0 6\n0000000000 65535 f \n'
        data += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets)
        return data + f'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()

    def test_pdf_preview_renders_only_first_page_and_preserves_file(self):
        import base64
        import shutil
        import struct
        if not shutil.which('pdftoppm'):
            self.skipTest('optional Poppler renderer is not installed')
        target = self.file('계약서 #.PDF')
        original = self.sample_pdf()
        target.write_bytes(original)
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        result = recent.preview(self.db, key)
        self.assertEqual(result['id'], key)
        self.assertEqual((result['kind'], result['width'], result['height']), ('pdf', 240, 320))
        data = base64.b64decode(result['png'], validate=True)
        self.assertLessEqual(len(data), 512 * 1024)
        self.assertEqual(struct.unpack('>II', data[16:24]), (240, 320))
        self.assertEqual(target.read_bytes(), original)

    def test_pdf_preview_rejects_invalid_oversized_private_and_executable_files(self):
        from unittest.mock import patch
        target = self.file('document.pdf')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        with patch('subprocess.run') as render:
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)
            target.write_bytes(self.sample_pdf())
            with target.open('r+b') as stream:
                stream.truncate(16 * 1024 * 1024 + 1)
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)
            target.write_bytes(self.sample_pdf())
            target.chmod(0o700)
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)
            target.chmod(0o600)
            self.write(self.bookmark(target.as_uri()), self.bookmark(target.as_uri(), extra='<private/>'))
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)
            render.assert_not_called()

    def test_pdf_preview_reports_renderer_errors_without_retry_or_open(self):
        from unittest.mock import patch
        target = self.file('document.pdf')
        target.write_bytes(self.sample_pdf())
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        for error in (FileNotFoundError(), recent.subprocess.TimeoutExpired('pdftoppm', 3),
                      recent.subprocess.CalledProcessError(1, 'pdftoppm')):
            with patch('subprocess.run', side_effect=error) as render:
                with self.assertRaises(recent.RecentError):
                    recent.preview(self.db, key)
                render.assert_called_once()

    def test_pdf_preview_rejects_bad_renderer_output_and_file_changes(self):
        from unittest.mock import patch
        target = self.file('document.pdf')
        target.write_bytes(self.sample_pdf())
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        for output in (b'', b'x' * (512 * 1024 + 1)):
            def render(*args, **kwargs):
                kwargs['stdout'].write(output)
            with patch('subprocess.run', side_effect=render):
                with self.assertRaises(recent.RecentError):
                    recent.preview(self.db, key)
        def change_file(stream):
            with target.open('ab') as changed:
                changed.write(b'\n')
            return {'kind': 'pdf', 'width': 1, 'height': 1, 'png': 'fixture'}
        with patch.object(recent, 'pdf_preview', side_effect=change_file):
            with self.assertRaisesRegex(recent.RecentError, '파일 상태가 바뀌었습니다'):
                recent.preview(self.db, key)

    def test_preview_image_is_bounded_png_without_original_metadata(self):
        try:
            from PIL import Image, PngImagePlugin
        except ImportError:
            self.skipTest('optional Pillow is not installed')
        import base64
        import io
        target = self.root / 'texture.png'
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text('Comment', 'private metadata')
        Image.new('RGB', (800, 400), 'red').save(target, pnginfo=metadata)
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        result = recent.preview(self.db, key)
        self.assertEqual(result['kind'], 'image')
        self.assertEqual(result['id'], key)
        self.assertEqual((result['width'], result['height']), (800, 400))
        with Image.open(io.BytesIO(base64.b64decode(result['png'], validate=True))) as thumb:
            self.assertEqual(thumb.format, 'PNG')
            self.assertEqual(thumb.size, (320, 160))
            self.assertNotIn('Comment', thumb.info)
        target.write_bytes(b'not an image')
        with self.assertRaises(recent.RecentError):
            recent.preview(self.db, key)
        Image.new('RGB', (4000, 4000)).save(target)
        with self.assertRaises(recent.RecentError):
            recent.preview(self.db, key)

    def test_jpeg_preview_downsamples_before_orientation_and_preserves_dimensions(self):
        try:
            from PIL import Image, ImageOps, ImageDraw
        except ImportError:
            self.skipTest('optional Pillow is not installed')
        import base64
        import io
        # Distinct quadrants make all eight EXIF transforms observable.
        original = Image.new('RGB', (1201, 801))
        draw = ImageDraw.Draw(original)
        for box, color in (((0, 0, 600, 400), 'red'), ((601, 0, 1200, 400), 'green'),
                           ((0, 401, 600, 800), 'blue'), ((601, 401, 1200, 800), 'yellow')):
            draw.rectangle(box, fill=color)
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                source = io.BytesIO()
                exif = original.getexif()
                exif[274] = orientation
                original.save(source, format='JPEG', exif=exif)
                source.seek(0)
                with Image.open(source) as decoded:
                    expected = ImageOps.exif_transpose(decoded)
                    dimensions = expected.size
                    expected.thumbnail((320, 320))
                source.seek(0)
                result = recent.image_preview(source, '.jpg')
                self.assertEqual((result['width'], result['height']), dimensions)
                with Image.open(io.BytesIO(base64.b64decode(result['png'], validate=True))) as thumb:
                    self.assertEqual(thumb.size, expected.size)
                    self.assertNotIn('exif', thumb.info)
                    for x, y in ((.25, .25), (.75, .25), (.25, .75), (.75, .75)):
                        point = (int(x * thumb.width), int(y * thumb.height))
                        self.assertTrue(all(abs(a - b) <= 8
                                            for a, b in zip(thumb.getpixel(point), expected.getpixel(point))))

    def test_jpeg_orientation_receives_only_small_pixels(self):
        try:
            from PIL import Image, ImageOps
        except ImportError:
            self.skipTest('optional Pillow is not installed')
        import io
        from unittest.mock import patch
        source = io.BytesIO()
        Image.new('RGB', (3000, 4000), 'red').save(source, format='JPEG')
        source.seek(0)
        transpose = ImageOps.exif_transpose
        seen = []
        def observe(image):
            seen.append(image.size)
            return transpose(image)
        with patch.object(ImageOps, 'exif_transpose', side_effect=observe):
            result = recent.image_preview(source, '.jpeg')
        self.assertEqual(seen, [(240, 320)])
        self.assertEqual((result['width'], result['height']), (3000, 4000))

    def test_preview_png_alpha_and_original_size_are_preserved(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('optional Pillow is not installed')
        import base64
        import io
        source = io.BytesIO()
        Image.new('RGBA', (800, 400), (10, 20, 30, 80)).save(source, format='PNG')
        source.seek(0)
        result = recent.image_preview(source, '.png')
        self.assertEqual((result['width'], result['height']), (800, 400))
        with Image.open(io.BytesIO(base64.b64decode(result['png'], validate=True))) as thumb:
            self.assertEqual(thumb.size, (320, 160))
            self.assertEqual(thumb.getpixel((100, 100))[3], 80)

    def test_preview_rejects_original_jpeg_size_above_limit_before_scaling(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('optional Pillow is not installed')
        import io
        source = io.BytesIO()
        Image.new('RGB', (4001, 3000)).save(source, format='JPEG')
        source.seek(0)
        with self.assertRaises(recent.RecentError):
            recent.image_preview(source, '.jpg')

    def test_preview_rejects_swapped_fifo_before_content_open(self):
        from unittest.mock import patch
        target = self.file('swap.txt')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        original_open = os.open
        content_opens = []
        pinned = []

        def swap(path, flags, *args, **kwargs):
            if Path(path) == target:
                target.unlink()
                os.mkfifo(target)
                fd = original_open(path, flags, *args, **kwargs)
                if flags & os.O_PATH:
                    pinned.append(fd)
                else:
                    content_opens.append(path)
                return fd
            if str(path).startswith('/proc/self/fd/'):
                content_opens.append(path)
            return original_open(path, flags, *args, **kwargs)

        with patch.object(os, 'open', side_effect=swap), \
                patch.object(recent, 'text_preview') as decode:
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)
            decode.assert_not_called()
        self.assertEqual(content_opens, [])
        self.assertEqual(len(pinned), 1)
        with self.assertRaises(OSError):
            os.fstat(pinned[0])

    def test_preview_reopens_pinned_inode_and_closes_descriptors(self):
        from unittest.mock import patch
        target = self.file('stable.txt')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        original_open = os.open
        pinned, reads = [], []

        def observe(path, flags, *args, **kwargs):
            fd = original_open(path, flags, *args, **kwargs)
            if Path(path) == target and flags & os.O_PATH:
                pinned.append(fd)
            elif Path(path) == target or str(path).startswith('/proc/self/fd/'):
                reads.append((str(path), fd))
            return fd

        for data in (b'data', b'\xff'):
            target.write_bytes(data)
            pinned.clear()
            reads.clear()
            with patch.object(os, 'open', side_effect=observe):
                if data == b'data':
                    self.assertEqual(recent.preview(self.db, key)['text'], 'data')
                else:
                    with self.assertRaises(recent.RecentError):
                        recent.preview(self.db, key)
            self.assertEqual(len(pinned), 1)
            self.assertEqual([path for path, _ in reads], [f'/proc/self/fd/{pinned[0]}'])
            for fd in pinned + [fd for _, fd in reads]:
                with self.assertRaises(OSError):
                    os.fstat(fd)

    def test_preview_size_limit_rejects_before_content_open(self):
        from unittest.mock import patch
        for name in ('large.png', 'large.pdf'):
            with self.subTest(name=name):
                target = self.file(name)
                with target.open('wb') as stream:
                    stream.truncate(16 * 1024 * 1024 + 1)
                self.write(self.bookmark(target.as_uri()))
                key = recent.list_recent(self.db)[0]['id']
                original_open = os.open
                content_opens = []

                def observe(path, flags, *args, **kwargs):
                    if (Path(path) == target and not flags & os.O_PATH
                            or str(path).startswith('/proc/self/fd/')):
                        content_opens.append(path)
                    return original_open(path, flags, *args, **kwargs)

                with patch.object(os, 'open', side_effect=observe):
                    with self.assertRaises(recent.RecentError):
                        recent.preview(self.db, key)
                self.assertEqual(content_opens, [])

    def test_preview_rejects_replacement_after_pin(self):
        from unittest.mock import patch
        target = self.file('selected.txt')
        replacement = self.file('new.txt')
        replacement.write_text('replacement')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        original_open = os.open
        changed = []

        def replace(path, flags, *args, **kwargs):
            if str(path).startswith('/proc/self/fd/'):
                replacement.replace(target)
                changed.append(True)
            return original_open(path, flags, *args, **kwargs)

        with patch.object(os, 'open', side_effect=replace):
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)
        self.assertEqual(changed, [True])
        self.assertEqual(target.read_text(), 'replacement')

    def test_preview_rechecks_identity_on_open(self):
        from unittest.mock import patch
        target = self.file('original.txt')
        replacement = self.file('replacement.txt')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        original_open = os.open
        def replace_before_open(path, *args, **kwargs):
            if Path(path) == target:
                replacement.replace(target)
            return original_open(path, *args, **kwargs)
        with patch.object(os, 'open', side_effect=replace_before_open):
            with self.assertRaises(recent.RecentError):
                recent.preview(self.db, key)

    def test_search_korean_initials_rank_filename_matches_before_limit(self):
        exact = self.file('프로젝트.blend')
        prefix = self.file('프로젝트 백업.blend')
        partial = self.file('새 프로젝트.blend')
        literal = self.file('ㅍㄹㅈㅌ.blend')
        folder = self.root / '프로젝트'
        folder.mkdir()
        unrelated = [self.file(f'프로젝트/document-{i:02}.txt') for i in range(25)]
        old = '2026-11-01T00:00:00Z'
        self.write(*(self.bookmark(path.as_uri()) for path in unrelated),
                   self.bookmark(partial.as_uri()), self.bookmark(prefix.as_uri()),
                   self.bookmark(exact.as_uri(), old), self.bookmark(literal.as_uri(), old))
        rows = recent.search_recent(self.db, 'ㅍㄹㅈㅌ')
        self.assertEqual([row['name'] for row in rows],
                         [literal.name, exact.name, prefix.name, partial.name])
        self.assertEqual(recent.resolve(self.db, rows[1]['id'], 'file', 'ㅍㄹㅈㅌ'), exact.as_uri())
        self.assertEqual([row['name'] for row in recent.search_recent(self.db, 'ㅍ ㄹ ㅈ ㅌ')],
                         [literal.name, exact.name, prefix.name, partial.name])
        self.assertEqual([row['name'] for row in recent.search_recent(self.db, '프로젝트')][:3],
                         [exact.name, prefix.name, partial.name])

    def test_search_korean_initials_combines_literal_terms_and_preserves_spelling(self):
        import unicodedata
        original = unicodedata.normalize('NFD', '캐릭터 모델') + '.blend'
        target = self.file(original)
        backup = self.file('캐릭터 모델.png')
        folder = self.root / '작업'
        folder.mkdir()
        other = self.file('작업/캐릭터 모델.blend')
        self.write(self.bookmark(target.as_uri()), self.bookmark(backup.as_uri()),
                   self.bookmark(other.as_uri()))
        rows = recent.search_recent(self.db, 'ㅋㄹㅌ ㅁㄷ ＢＬＥＮＤ')
        self.assertEqual({row['name'] for row in rows}, {target.name, other.name})
        self.assertEqual(len(rows), 2)
        for row in rows:
            selected = target if row['name'] == target.name else other
            self.assertEqual(recent.resolve(self.db, row['id'], 'file', 'ㅋㄹㅌ ㅁㄷ ＢＬＥＮＤ'), selected.as_uri())
        self.assertEqual([row['folder'] for row in recent.search_recent(self.db, 'ㅋㄹㅌ 작업')], [str(folder)])
        self.assertEqual(recent.search_recent(self.db, 'ㅋㄹㅌ missing'), [])

    def test_search_korean_initials_keeps_privacy_open_policy_and_single_initial_rule(self):
        public = self.file('계약서.txt')
        private = self.file('계약서.pdf')
        script = self.file('계약서.sh', 0o700)
        partial = self.file('새 계약서.txt')
        self.write(self.bookmark(private.as_uri()), self.bookmark(private.as_uri(), extra='<private/>'),
                   self.bookmark(public.as_uri()), self.bookmark(script.as_uri()),
                   self.bookmark(partial.as_uri()), self.bookmark((self.root / '계약서.md').as_uri()))
        rows = recent.search_recent(self.db, 'ㄱㅇㅅ')
        self.assertEqual({row['name'] for row in rows}, {public.name, script.name, partial.name})
        self.assertEqual({row['name'] for row in recent.search_recent(self.db, 'ㄱ')}, {public.name, script.name})
        blocked = next(row for row in rows if row['name'] == script.name)
        self.assertFalse(blocked['canOpen'])
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, blocked['id'], 'file', 'ㄱㅇㅅ')
        self.assertEqual(recent.resolve(self.db, blocked['id'], 'folder', 'ㄱㅇㅅ'), self.root.as_uri())
        public.unlink()
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, next(row['id'] for row in rows if row['name'] == public.name), 'file', 'ㄱㅇㅅ')

    def test_search_korean_initials_exact_old_name_survives_twenty_newer_matches(self):
        exact = self.file('프로젝트.blend')
        newer = [self.file(f'새 프로젝트-{i:02}.blend') for i in range(25)]
        self.write(self.bookmark(exact.as_uri(), '2026-11-01T00:00:00Z'),
                   *(self.bookmark(path.as_uri()) for path in newer))
        rows = recent.search_recent(self.db, 'ㅍㄹㅈㅌ')
        self.assertEqual(len(rows), recent.LIMIT)
        self.assertEqual(rows[0]['name'], exact.name)
        self.assertEqual(recent.resolve(self.db, rows[0]['id'], 'file', 'ㅍㄹㅈㅌ'), exact.as_uri())

    def test_reveal_sends_only_validated_file_uri_to_file_manager(self):
        from unittest.mock import patch
        target = self.file('한글 # 100% $(echo test).blend')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        with patch('subprocess.run') as call:
            self.assertEqual(recent.reveal(self.db, key), {'id': key, 'requested': True})
            call.assert_called_once_with(
                ['busctl', '--user', '--timeout=3s', '--allow-interactive-authorization=no',
                 'call', 'org.freedesktop.FileManager1', '/org/freedesktop/FileManager1',
                 'org.freedesktop.FileManager1', 'ShowItems', 'ass', '1', target.as_uri(), ''],
                check=True, timeout=4, stdout=recent.subprocess.DEVNULL, stderr=recent.subprocess.DEVNULL)
        self.assertEqual(target.read_text(), 'data')

    def test_reveal_selects_executable_without_opening_it(self):
        from unittest.mock import patch
        target = self.file('script.sh', 0o700)
        self.write(self.bookmark(target.as_uri()))
        row = recent.list_recent(self.db)[0]
        self.assertFalse(row['canOpen'])
        with patch('subprocess.run') as call:
            recent.reveal(self.db, row['id'])
            self.assertEqual(call.call_args.args[0][-4:], ['ass', '1', target.as_uri(), ''])
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, row['id'], 'file')

    def test_reveal_rechecks_record_and_excludes_unsafe_targets(self):
        from unittest.mock import patch
        target = self.file('model.blend')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        with patch('subprocess.run') as call:
            for invalid in (str(target), 'b' * 64, None):
                with self.assertRaises(recent.RecentError):
                    recent.reveal(self.db, invalid)
            self.write(self.bookmark(target.as_uri()), self.bookmark(target.as_uri(), extra='<private/>'))
            with self.assertRaises(recent.RecentError):
                recent.reveal(self.db, key)
            self.write(self.bookmark(target.as_uri()))
            target.unlink()
            with self.assertRaises(recent.RecentError):
                recent.reveal(self.db, key)
            target.symlink_to(self.file('other.blend'))
            with self.assertRaises(recent.RecentError):
                recent.reveal(self.db, key)
            call.assert_not_called()

    def test_reveal_failure_or_timeout_does_not_retry_or_open_file(self):
        from unittest.mock import patch
        import subprocess
        target = self.file('model.blend')
        self.write(self.bookmark(target.as_uri()))
        key = recent.list_recent(self.db)[0]['id']
        for error in (FileNotFoundError(), subprocess.CalledProcessError(1, 'busctl'),
                      subprocess.TimeoutExpired('busctl', 4)):
            with patch('subprocess.run', side_effect=error) as call:
                with self.assertRaisesRegex(recent.RecentError, '폴더 열기'):
                    recent.reveal(self.db, key)
                call.assert_called_once()

    def test_replaced_or_modified_bookmarks_never_publish_old_privacy_state(self):
        target = self.file('private.txt')
        public = self.bookmark(target.as_uri())
        private = self.bookmark(target.as_uri(), extra='<private/>')
        parse = recent.ET.fromstring
        for replace in (False, True):
            with self.subTest(replace=replace):
                self.write(public)
                def change_after_read(text):
                    if replace:
                        replacement = self.root / 'replacement.xbel'
                        replacement.write_text('<xbel>' + private + '</xbel>')
                        replacement.replace(self.db)
                    else:
                        self.write(private)
                    return parse(text)
                with patch.object(recent.ET, 'fromstring', side_effect=change_after_read):
                    with self.assertRaises(recent.RecentError):
                        recent.list_recent(self.db)
                self.assertEqual(recent.list_recent(self.db), [])


class RecentImageBufferTests(unittest.TestCase):
    def test_unoriented_png_and_webp_skip_full_size_transpose(self):
        try:
            from PIL import Image, ImageOps, PngImagePlugin, features
        except ImportError:
            self.skipTest('Pillow unavailable')
        for fmt, suffix in (('PNG', '.png'), ('WEBP', '.webp')):
            if fmt == 'WEBP' and not features.check('webp'):
                continue
            for orientation in (None, 1, 9):
                with self.subTest(format=fmt, orientation=orientation):
                    image = Image.new('RGBA', (641, 321), (7, 19, 231, 73))
                    image.paste((255, 0, 0, 127), (0, 0, 70, 90))
                    exif = Image.Exif()
                    if orientation is not None:
                        exif[274] = orientation
                    exif[0x010e] = 'private'
                    raw = io.BytesIO()
                    options = {'exif': exif, 'icc_profile': b'private profile'}
                    if fmt == 'PNG':
                        metadata = PngImagePlugin.PngInfo()
                        metadata.add_text('Comment', 'private')
                        options['pnginfo'] = metadata
                    else:
                        options['lossless'] = True
                    image.save(raw, format=fmt, **options)
                    original = raw.getvalue()
                    with Image.open(io.BytesIO(original)) as expected:
                        expected.thumbnail((320, 320))
                        pixels = expected.convert('RGBA').tobytes()
                    with patch.object(ImageOps, 'exif_transpose', wraps=ImageOps.exif_transpose) as transpose:
                        value = recent.image_preview(io.BytesIO(original), suffix)
                    transpose.assert_not_called()
                    self.assertEqual((value['width'], value['height']), (641, 321))
                    with Image.open(io.BytesIO(base64.b64decode(value['png']))) as result:
                        self.assertEqual(result.size, (320, 160))
                        self.assertEqual(result.tobytes(), pixels)
                        self.assertFalse(result.info)

    def test_orientation_still_applies_before_nonjpeg_downsampling(self):
        try:
            from PIL import Image, ImageOps, features
        except ImportError:
            self.skipTest('Pillow unavailable')
        for fmt, suffix in (('PNG', '.png'), ('WEBP', '.webp')):
            if fmt == 'WEBP' and not features.check('webp'):
                continue
            for orientation in range(2, 9):
                with self.subTest(format=fmt, orientation=orientation):
                    image = Image.new('RGBA', (641, 321), (7, 19, 231, 73))
                    image.paste((255, 0, 0, 127), (0, 0, 70, 90))
                    exif = Image.Exif()
                    exif[274] = orientation
                    raw = io.BytesIO()
                    image.save(raw, format=fmt, exif=exif)
                    with Image.open(io.BytesIO(raw.getvalue())) as source:
                        expected = ImageOps.exif_transpose(source)
                        dimensions = expected.size
                        expected.thumbnail((320, 320))
                        pixels = expected.convert('RGBA').tobytes()
                    value = recent.image_preview(io.BytesIO(raw.getvalue()), suffix)
                    self.assertEqual((value['width'], value['height']), dimensions)
                    with Image.open(io.BytesIO(base64.b64decode(value['png']))) as result:
                        self.assertEqual(result.size, expected.size)
                        self.assertEqual(result.tobytes(), pixels)
                        self.assertFalse(result.info)


class BookmarkReadAllocationTests(unittest.TestCase):
    def test_size_hint_and_underreported_data_keep_existing_bounds(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'recently-used.xbel'
            raw = b'<xbel><bookmark href="file:///tmp/a.txt"/></xbel>'
            path.write_bytes(raw)
            fdopen = os.fdopen
            requests = []

            @contextmanager
            def observe(fd, mode):
                with fdopen(fd, mode) as stream:
                    with patch.object(stream, 'read', wraps=stream.read) as read:
                        yield stream
                        requests.extend(call.args[0] for call in read.call_args_list)

            with patch.object(recent.os, 'fdopen', side_effect=observe):
                self.assertEqual(recent.read_bookmarks(path)[0].get('href'), 'file:///tmp/a.txt')
            self.assertEqual(requests, [len(raw) + 1])
            fstat = os.fstat

            def underreported(fd):
                info = fstat(fd)
                return SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid, st_size=0,
                                       st_dev=info.st_dev, st_ino=info.st_ino,
                                       st_mtime_ns=info.st_mtime_ns, st_ctime_ns=info.st_ctime_ns)

            with patch.object(recent.os, 'fstat', side_effect=underreported), \
                    patch.object(Path, 'lstat', return_value=SimpleNamespace(
                        st_mode=path.stat().st_mode, st_uid=path.stat().st_uid, st_size=0,
                        st_dev=path.stat().st_dev, st_ino=path.stat().st_ino,
                        st_mtime_ns=path.stat().st_mtime_ns, st_ctime_ns=path.stat().st_ctime_ns)):
                with patch.object(recent, 'MAX_BYTES', len(raw)):
                    self.assertEqual(len(recent.read_bookmarks(path)), 1)
                with patch.object(recent, 'MAX_BYTES', len(raw) - 1):
                    with self.assertRaises(recent.RecentError):
                        recent.read_bookmarks(path)
            with patch.object(recent, 'MAX_BYTES', len(raw) - 1):
                with self.assertRaises(recent.RecentError):
                    recent.read_bookmarks(path)
            path.write_bytes(b'<!DOCTYPE xbel><xbel/>')
            with self.assertRaises(recent.RecentError):
                recent.read_bookmarks(path)
            path.write_bytes(b'<xbel/>\0')
            with self.assertRaises(recent.RecentError):
                recent.read_bookmarks(path)



class RecentFilesWorkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'recently-used.xbel'

    def bookmark(self, name, when='2026-12-04T12:00:00Z', private=False):
        uri = (self.root / name).as_uri()
        if not (self.root / name).exists():
            (self.root / name).write_text('data')
        return ('<bookmark href=' + quoteattr(uri) + ' visited=' + quoteattr(when) + '>'
                + ('<private/>' if private else '') + '</bookmark>')

    def write(self, rows):
        self.db.write_text('<xbel>' + ''.join(rows) + '</xbel>')

    def test_search_dates_only_for_matches_and_rank_once_per_path(self):
        rows = [self.bookmark(f'unrelated{i}.txt', 'invalid') for i in range(30)]
        rows += [self.bookmark('작업.blend', '2026-12-01T00:00:00Z'),
                 self.bookmark('작업.blend', '2026-12-05T00:00:00Z'),
                 self.bookmark('작업2.blend'), self.bookmark('작업3.blend', private=True),
                 self.bookmark('작업3.blend')]
        self.write(rows)
        with patch.object(recent, 'date_of', wraps=recent.date_of) as dates, \
                patch.object(recent, 'search_rank', wraps=recent.search_rank) as ranks:
            found = recent.search_recent(self.db, 'ㅈㅇ')
        self.assertEqual([row['name'] for row in found], ['작업.blend', '작업2.blend'])
        self.assertEqual(dates.call_count, 3)
        self.assertEqual(len({call.args[0] for call in ranks.call_args_list}), ranks.call_count)

    def test_nonprefix_search_does_not_normalize_stem(self):
        class Target:
            name = '한글 Café.blend'

            @property
            def stem(self):
                raise AssertionError('nonprefix does not need a stem')

            def __str__(self):
                return '/project/' + self.name

        terms = recent.search_terms('CAFÉ')
        self.assertEqual(recent.search_rank(Target(), terms, ' '.join(terms)), 3)

    def test_selected_action_stops_metadata_at_target_but_obeys_limit(self):
        self.write([self.bookmark(f'{i:02d}.txt') for i in range(25)])
        first, *_, last = recent.list_recent(self.db)
        target = self.root / first['name']
        real = Path.lstat
        seen = []

        def observe(path, *args, **kwargs):
            seen.append(path)
            return real(path, *args, **kwargs)

        with patch.object(Path, 'lstat', observe):
            self.assertEqual(recent.resolve(self.db, first['id'], 'file'), target.as_uri())
            self.assertEqual(seen, [self.db, target, self.db])
            seen.clear()
            self.assertEqual(recent.properties(self.db, first['id'])['sizeBytes'], '4')
            self.assertEqual(seen, [self.db, target, self.db])
            seen.clear()
            self.assertEqual(recent.resolve(self.db, last['id'], 'file'), (self.root / last['name']).as_uri())
            self.assertEqual(seen[0], self.db)
            self.assertEqual(seen[-1], self.db)
            self.assertEqual(len(seen[1:-1]), recent.LIMIT)
        outside = self.root / '24.txt'
        import hashlib
        outside_id = hashlib.sha256(outside.as_uri().encode()).hexdigest()
        with self.assertRaises(recent.RecentError):
            recent.resolve(self.db, outside_id, 'file')

    def test_late_private_duplicate_still_excluded_and_missing_skipped(self):
        rows = [self.bookmark('00.txt'), self.bookmark('01.txt'), self.bookmark('02.txt')]
        rows.append(self.bookmark('00.txt', private=True))
        self.write(rows)
        (self.root / '01.txt').unlink()
        result = recent.list_recent(self.db)
        self.assertEqual([row['name'] for row in result], ['02.txt'])
        self.assertEqual(recent.resolve(self.db, result[0]['id'], 'file'), (self.root / '02.txt').as_uri())


class ProviderPublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / 'recently-used.xbel'
        self.target = self.root / '한글 asset.blend'
        self.target.write_bytes(b'data')
        self.public = '<xbel><bookmark href=' + quoteattr(self.target.as_uri()) + ' /></xbel>'
        self.private = self.public.replace(' />', '><private/></bookmark>')
        self.db.write_text(self.public)
        self.key = recent.list_recent(self.db)[0]['id']

    def mutate(self, change):
        if change == 'rewrite':
            self.db.write_text(self.private)
        elif change == 'replace':
            replacement = self.db.with_suffix('.new')
            replacement.write_text(self.private)
            replacement.replace(self.db)
        else:
            self.db.unlink()

    def test_provider_retired_during_target_metadata_never_publishes(self):
        operations = [lambda: recent.list_recent(self.db),
                      lambda: recent.list_recent(self.db, include_properties=True),
                      lambda: recent.search_recent(self.db, 'asset'),
                      lambda: recent.resolve(self.db, self.key, 'file'),
                      lambda: recent.resolve(self.db, self.key, 'folder', 'asset'),
                      lambda: recent.properties(self.db, self.key),
                      lambda: recent.reveal(self.db, self.key)]
        original = Path.lstat
        for change in ('rewrite', 'replace', 'remove'):
            for index, operation in enumerate(operations):
                with self.subTest(change=change, operation=index):
                    self.db.write_text(self.public)
                    def observe(path, *args, **kwargs):
                        result = original(path, *args, **kwargs)
                        if path == self.target:
                            self.mutate(change)
                        return result
                    with patch.object(Path, 'lstat', observe), patch.object(recent.subprocess, 'run') as send:
                        with self.assertRaises(recent.RecentError):
                            operation()
                        send.assert_not_called()
                    self.assertEqual(recent.list_recent(self.db), [])

    def test_empty_missing_provider_remains_empty(self):
        self.db.unlink()
        self.assertEqual(recent.list_recent(self.db), [])
        self.assertEqual(recent.search_recent(self.db, 'asset'), [])

    def test_normal_metadata_and_action_keep_previous_contract(self):
        self.assertEqual(recent.resolve(self.db, self.key, 'file'), self.target.as_uri())
        self.assertEqual(recent.properties(self.db, self.key)['sizeBytes'], '4')
        with patch.object(recent.subprocess, 'run') as send:
            self.assertEqual(recent.reveal(self.db, self.key), {'id': self.key, 'requested': True})
            self.assertIn(self.target.as_uri(), send.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
