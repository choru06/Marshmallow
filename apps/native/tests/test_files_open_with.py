"""Installed "open with" candidates: XDG desktop entries and mimeapps.list, no launch."""
import os
from pathlib import Path
import tempfile
import unittest

from apps.native import open_with
from apps.native.open_with import (exec_program, guess_mime, mime_family, open_with_candidates,
                                   parse_desktop_entry, parse_mimeapps, rank_candidates)


def entry(name, mime, **extra):
    lines = ['[Desktop Entry]', 'Type=Application', f'Name={name}', 'Exec=/bin/true %f',
             f'MimeType={mime}']
    lines += [f'{key}={value}' for key, value in extra.items()]
    return '\n'.join(lines) + '\n'


class GuessMimeTests(unittest.TestCase):
    def test_names_with_hangul_spaces_and_special_characters(self):
        for name, mime in (('/홈/사진 모음/여름 #1 (최종).JPG', 'image/jpeg'),
                           ('보고서 [초안] & 메모.txt', 'text/plain'),
                           ('/tmp/압축 파일.tar.gz', 'application/x-compressed-tar'),
                           ('backup.TAR', 'application/x-tar'), ('문서.pdf', 'application/pdf'),
                           ('README', 'application/octet-stream'),
                           ('.hidden', 'application/octet-stream'),
                           ('알 수 없음.qqq', 'application/octet-stream')):
            with self.subTest(name=name):
                self.assertEqual(guess_mime(name), mime)
        self.assertEqual(guess_mime(os.fsencode('/tmp/그림.png')), 'image/png')

    def test_parent_types(self):
        self.assertEqual(mime_family('text/x-python'), ('text/x-python', 'text/plain'))
        self.assertEqual(mime_family('application/json'),
                         ('application/json', 'application/javascript', 'text/plain'))
        self.assertEqual(mime_family('image/png'), ('image/png',))


class ParserTests(unittest.TestCase):
    def test_desktop_entry_reads_only_main_group(self):
        keys = parse_desktop_entry('# c\n[Desktop Entry]\nName=Viewer\nName[ko]=뷰어\nName=Later\n'
                                   '[Desktop Action new]\nName=Other\nExec=bad\n')
        self.assertEqual(keys, {'Name': 'Viewer', 'Name[ko]': '뷰어'})

    def test_mimeapps_groups(self):
        parsed = parse_mimeapps('[Default Applications]\nimage/png=a.desktop;b.desktop;\n'
                                '[Added Associations]\ntext/plain=c.desktop\n'
                                '[Removed Associations]\nimage/png=d.desktop;\n[Other]\nx=y\n')
        self.assertEqual(parsed, {'default': {'image/png': ['a.desktop', 'b.desktop']},
                                  'added': {'text/plain': ['c.desktop']},
                                  'removed': {'image/png': ['d.desktop']}})


class CandidateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / '홈 폴더'
        self.system = self.root / 'system share'
        for directory in (self.home / 'applications', self.system / 'applications/kde',
                          self.root / 'config'):
            directory.mkdir(parents=True)
        self.env = {'HOME': str(self.root), 'XDG_DATA_HOME': str(self.home),
                    'XDG_DATA_DIRS': f'relative:{self.system}', 'XDG_CONFIG_HOME': str(self.root / 'config'),
                    'XDG_CONFIG_DIRS': str(self.root / 'no-config'), 'LANG': 'ko_KR.UTF-8',
                    'XDG_CURRENT_DESKTOP': 'Marshmallow'}
        open_with._CACHE.clear()
        self.addCleanup(open_with._CACHE.clear)

    def write(self, base, name, text):
        path = base / 'applications' / name
        path.write_text(text, encoding='utf-8')
        return path

    def ids(self, path, **kwargs):
        return [row['id'] for row in open_with_candidates(path, env=self.env, **kwargs)['apps']]

    def test_default_added_and_declared_order_without_launching(self):
        self.write(self.system, 'viewer.desktop', entry('Viewer', 'image/png;', **{'Name[ko]': '사진 보기'}))
        self.write(self.system, 'editor.desktop', entry('Editor', 'image/png;image/jpeg;'))
        self.write(self.system, 'kde/paint.desktop', entry('Paint', 'image/png;'))
        self.write(self.system, 'removed.desktop', entry('Aaa removed', 'image/png;'))
        self.write(self.system, 'hidden.desktop', entry('Hidden', 'image/png;', Hidden='true'))
        self.write(self.system, 'missing.desktop', entry('Missing', 'image/png;',
                                                         TryExec='/nonexistent/mallow-viewer'))
        self.write(self.system, 'elsewhere.desktop', entry('Elsewhere', 'image/png;', OnlyShowIn='GNOME;'))
        self.write(self.system, 'link.desktop', '[Desktop Entry]\nType=Link\nName=L\nURL=x\n')
        (self.root / 'config/mimeapps.list').write_text(
            '[Default Applications]\nimage/png=absent.desktop;kde-paint.desktop;\n'
            '[Added Associations]\nimage/png=editor.desktop;\n'
            '[Removed Associations]\nimage/png=removed.desktop;\n', encoding='utf-8')
        result = open_with_candidates(str(self.root / '사진 #1 (복사본).png'), env=self.env)
        self.assertEqual(result['mime'], 'image/png')
        self.assertEqual([row['id'] for row in result['apps']],
                         ['kde-paint.desktop', 'editor.desktop', 'viewer.desktop'])
        self.assertEqual([row['default'] for row in result['apps']], [True, False, False])
        self.assertEqual(result['apps'][2]['name'], '사진 보기')
        # Rows describe apps only; no command line is exposed or executed here.
        self.assertTrue(all(set(row) == {'id', 'name', 'icon', 'default'} for row in result['apps']))

    def test_user_entry_masks_system_entry_and_desktop_specific_list(self):
        self.write(self.system, 'viewer.desktop', entry('System', 'text/plain;'))
        self.write(self.system, 'other.desktop', entry('Other', 'text/plain;'))
        self.write(self.home, 'viewer.desktop', entry('Mine', 'text/plain;', Hidden='true'))
        self.assertEqual(self.ids('메모 파일.py'), ['other.desktop'])
        (self.root / 'config/marshmallow-mimeapps.list').write_text(
            '[Removed Associations]\ntext/plain=other.desktop;\n', encoding='utf-8')
        self.assertEqual(self.ids('메모 파일.py'), [])

    def test_cache_follows_installed_entries_and_unknown_types_are_empty(self):
        self.assertEqual(self.ids('a.zip'), [])
        self.write(self.system, 'ark.desktop', entry('Ark', 'application/zip;application/x-tar;'))
        # A distinct directory stamp even on coarse filesystem timestamps.
        os.utime(self.system / 'applications', ns=(1, 1))
        self.assertEqual(self.ids('a.zip'), ['ark.desktop'])
        self.assertEqual(self.ids('a.tar'), ['ark.desktop'])
        self.assertEqual(open_with_candidates('binary', env=self.env),
                         {'mime': 'application/octet-stream', 'apps': []})

    def test_oversized_or_unreadable_entries_are_skipped(self):
        self.write(self.system, 'big.desktop', entry('Big', 'text/plain;') + '#' * open_with.MAX_ENTRY_BYTES)
        self.write(self.system, 'bad.desktop', '[Desktop Entry]\nType=Application\n')
        self.write(self.system, 'ok.desktop', entry('Ok', 'text/plain;'))
        self.assertEqual(self.ids('a.txt'), ['ok.desktop'])

    def test_control_characters_are_removed_from_labels(self):
        self.write(self.system, 'odd.desktop', entry('Bad‮Name\x07', 'text/plain;'))
        self.assertEqual(open_with_candidates('a.txt', env=self.env)['apps'][0]['name'], 'BadName')

    def test_nodisplay_and_missing_programs(self):
        self.write(self.system, 'helper.desktop', entry('Helper', 'text/plain;', NoDisplay='true'))
        self.write(self.system, 'gone.desktop', entry('Gone', 'text/plain;').replace(
            'Exec=/bin/true %f', 'Exec="/nonexistent/mallow viewer" %f'))
        self.write(self.system, 'ok.desktop', entry('Ok', 'text/plain;'))
        # A NoDisplay entry is not offered, and an entry whose program is missing never is.
        self.assertEqual(self.ids('메모.txt'), ['ok.desktop'])
        (self.root / 'config/mimeapps.list').write_text(
            '[Default Applications]\ntext/plain=gone.desktop;helper.desktop;\n', encoding='utf-8')
        # ... but an explicitly chosen default still counts, as in default-apps.
        self.assertEqual(self.ids('메모.txt'), ['helper.desktop', 'ok.desktop'])


class RankingTests(unittest.TestCase):
    """Pure precedence rules shared with the Rust default-apps helper."""

    @staticmethod
    def app(desktop_id, *types, shown=True):
        return {'id': desktop_id, 'name': desktop_id, 'icon': '', 'shown': shown, 'mimeTypes': types}

    @staticmethod
    def lists(default=None, added=None, removed=None):
        return {'default': default or {}, 'added': added or {}, 'removed': removed or {}}

    def ranked(self, mime, apps, mimeapps):
        return [row['id'] for row in rank_candidates(mime, {app['id']: app for app in apps}, mimeapps)]

    def test_removal_applies_to_its_own_list_and_less_important_ones(self):
        apps = [self.app('a', 'text/plain'), self.app('b'), self.app('c')]
        mimeapps = [self.lists(added={'text/plain': ['b']}, removed={'text/plain': ['a', 'b']}),
                    self.lists(added={'text/plain': ['c', 'a']})]
        self.assertEqual(self.ranked('text/plain', apps, mimeapps), ['c'])

    def test_exact_type_default_beats_a_parent_default_of_a_more_important_list(self):
        apps = [self.app('editor', 'text/plain'), self.app('ide', 'text/x-python')]
        mimeapps = [self.lists(default={'text/plain': ['editor']}),
                    self.lists(default={'text/x-python': ['missing', 'ide']})]
        rows = rank_candidates('text/x-python', {app['id']: app for app in apps}, mimeapps)
        self.assertEqual([(row['id'], row['default']) for row in rows],
                         [('ide', True), ('editor', False)])

    def test_limit(self):
        apps = [self.app(f'app{index:02}', 'image/png') for index in range(70)]
        self.assertEqual(len(self.ranked('image/png', apps, [])), open_with.MAX_ROWS)

    def test_exec_program(self):
        for line, program in (('/usr/bin/viewer %F', '/usr/bin/viewer'), ('"/opt/My App/run" %u', '/opt/My App/run'),
                              ('gimp-2.10', 'gimp-2.10'), ('%f', ''), ('A=1 prog', ''), ('', ''),
                              ('"unterminated', '')):
            with self.subTest(line=line):
                self.assertEqual(exec_program(line), program)


if __name__ == '__main__':
    unittest.main()
