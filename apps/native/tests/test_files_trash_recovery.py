"""Storage errors at either side of trash operations, under generated roots only."""
import errno
import tempfile
from pathlib import Path
from unittest.mock import patch

from apps.native.tests.test_files_host_workflows import FilesHost, FilesHostTestCase


class FilesTrashRecoveryTests(FilesHostTestCase):
    def setUp(self):
        # Both stores belong to this fixture. Standard trash requires a
        # data directory inside the generated home.
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        home = root / 'home'
        home.mkdir()
        self.paths = tuple(home / name for name in ('a.txt', '두 번째.txt', 'c.txt'))
        self.payloads = [path.name.encode() for path in self.paths]
        for path, data in zip(self.paths, self.payloads):
            path.write_bytes(data)
        self.host = FilesHost(files_home=home, favorites_path=root / 'places.json',
                              trash_root=root / 'private', standard_trash_data_home=home / '.data')
        self.engine = None
        self.addCleanup(self.dispose)
        self.host.setAutoRefreshBlocked(True)
        self.host.goHome()
        self.wait_idle()

    def records(self):
        self.assertTrue(self.host.listTrash())
        self.wait_idle()
        return self.host.trashRows

    def prepare(self, action):
        first = str(self.paths[0])
        if action == 'batch':
            self.assertTrue(self.host.setCopySelectionMode(True))
            for path in self.paths:
                self.assertTrue(self.host.toggleCopySelection(str(path)))
            return self.host.confirmTrashBatch, (self.host.prepareTrashBatch(),)
        token = self.host.prepareTrashEntry(first)
        if action == 'put':
            return self.host.confirmTrashEntry, (token, first)
        self.assertTrue(self.host.confirmTrashEntry(token, first))
        self.wait_idle()
        record, = self.records()
        key = record['id']
        return self.host.confirmTrashRestore, (self.host.prepareTrashRestore(key), key)

    def exercise(self, action, code, after_move):
        confirm, approval = self.prepare(action)
        self.assertTrue(approval[0])
        operation = 'restore' if action == 'restore' else 'put'
        original = getattr(self.host._trash, operation)

        def fail(*args):
            if action == 'batch' and args[0] == str(self.paths[0]):
                return original(*args)
            if after_move:
                original(*args)
            raise OSError(code, 'internal detail', 'internal-filename')

        with patch.object(self.host._trash, operation, side_effect=fail) as attempts:
            self.assertTrue(confirm(*approval))
            self.wait_idle()
            message = self.host.trashMessage
            self.assertFalse(confirm(*approval))
            self.assertEqual(attempts.call_count, 2 if action == 'batch' else 1)
            if action == 'restore':
                # Inspect the cached view BEFORE a fresh list can hide a stale
                # row. A failed receipt can follow a successful rename.
                listed = [row['id'] for row in self.host.trashRows]
                retry = self.host.prepareTrashRestore(approval[1])
                self.host.cancelTrashApproval()

        # Re-read both sides before restoring. Only the first batch item was
        # acknowledged, even when the second reached the trash before error.
        if action == 'batch':
            expected = self.paths[:2] if after_move else self.paths[:1]
        elif action == 'restore':
            expected = () if after_move else self.paths[:1]
        else:
            expected = self.paths[:1] if after_move else ()
        records = self.records()
        self.assertCountEqual([row['path'] for row in records], map(str, expected))
        self.assertEqual([path for path in self.paths if not path.exists()], list(expected))
        for row in records:
            key = row['id']
            self.assertTrue(self.host.confirmTrashRestore(self.host.prepareTrashRestore(key), key))
            self.wait_idle()
        self.assertEqual([path.read_bytes() for path in self.paths], self.payloads)
        self.assertFalse(self.records())
        if action == 'restore':
            confirmed_collision = code == errno.EEXIST and not after_move
            self.assertEqual(listed, [approval[1]] if confirmed_collision else [])
            self.assertEqual(bool(retry), confirmed_collision)
        return message

    def check_errors(self, action):
        for store in ('private', 'standard'):
            self.assertTrue(self.host.selectTrashStore(store))
            for code, cause in ((errno.ENOSPC, '저장 공간'), (errno.EDQUOT, '할당량'),
                                (errno.EROFS, '읽기 전용'), (errno.EFBIG, '파일 크기'),
                                (errno.ENODEV, '장치'), (errno.ENXIO, '장치'),
                                (errno.EIO, '입출력'), (errno.EACCES, '접근 권한'), (errno.EPERM, '작업 권한'),
                                (errno.EXDEV, '같은 파일시스템'), (errno.ENOSYS, '덮어쓰기 없는 이동'),
                                (errno.EOPNOTSUPP, '덮어쓰기 없는 이동'), (None, None)):
                for late in (False, True):
                    with self.subTest(store=store, code=code, after_move=late):
                        message = self.exercise(action, code, late)
                        if action == 'batch':
                            # Only the approved path may be displayed. Its
                            # name can itself contain any diagnostic text.
                            suffix = '\n' + str(self.paths[1])
                            self.assertTrue(message.endswith(suffix))
                            message = message.removesuffix(suffix)
                            self.assertIn('파일 상태 확인 필요', message)
                            self.assertIn('이동 1개 · 미시도 1개 · 중단 항목 1개', message)
                        if cause:
                            self.assertIn(cause, message)
                        self.assertIn('원래 위치와 휴지통을 확인하세요', message)
                        for text in ('internal', '다시 시도', '완료', '삭제하지', '이동했습니다', '복원했습니다', '유지했습니다'):
                            self.assertNotIn(text, message)

    def test_put_errors(self):
        self.check_errors('put')

    def test_restore_errors(self):
        self.check_errors('restore')

    def test_batch_errors(self):
        self.check_errors('batch')

    def test_restore_collision_does_not_assume_the_trash_record_survived(self):
        for store in ('private', 'standard'):
            self.assertTrue(self.host.selectTrashStore(store))
            for late in (False, True):
                with self.subTest(store=store, after_move=late):
                    message = self.exercise('restore', errno.EEXIST, late)
                    self.assertIn('같은 이름', message)
                    self.assertIn('원래 위치와 휴지통을 확인하세요', message)
                    self.assertNotIn('유지했습니다', message)

    def test_restore_collision_requires_a_fresh_matching_record_and_new_approval(self):
        for store in ('private', 'standard'):
            self.assertTrue(self.host.selectTrashStore(store))
            for proof in ('match', 'changed', 'unreadable'):
                with self.subTest(store=store, proof=proof):
                    confirm, (token, key) = self.prepare('restore')
                    source = self.paths[0]
                    source.write_bytes(b'other')
                    read = self.host._trash.list

                    def recheck():
                        if proof == 'unreadable':
                            raise OSError(errno.EIO, 'internal')
                        rows, skipped = read()
                        if proof == 'changed':
                            # Same display fields and ID, different metadata.
                            rows[0]['metadata'] = ()
                        return rows, skipped

                    with patch.object(self.host._trash, 'list', side_effect=recheck):
                        self.assertTrue(confirm(token, key))
                        self.wait_idle()
                    self.assertEqual(source.read_bytes(), b'other')
                    self.assertIn('같은 이름', self.host.trashMessage)
                    self.assertFalse(confirm(token, key))
                    alternate = source.with_suffix(f'.{store}-{proof}')
                    source.rename(alternate)
                    if proof != 'match':
                        cached = self.host.trashRows
                        stale = self.host.prepareTrashRestore(key)
                        self.assertEqual([row['id'] for row in self.records()], [key])
                    fresh = self.host.prepareTrashRestore(key)
                    self.assertTrue(fresh)
                    self.assertNotEqual(fresh, token)
                    self.assertTrue(confirm(fresh, key))
                    self.wait_idle()
                    self.assertEqual(source.read_bytes(), self.payloads[0])
                    self.assertEqual(alternate.read_bytes(), b'other')
                    if proof != 'match':
                        self.assertFalse(cached)
                        self.assertFalse(stale)

    def test_restore_failure_withdraws_only_the_attempted_row(self):
        for store in ('private', 'standard'):
            self.assertTrue(self.host.selectTrashStore(store))
            for cause in ('restored elsewhere', ValueError, RuntimeError):
                with self.subTest(store=store, cause=cause):
                    for path in self.paths[:2]:
                        token = self.host.prepareTrashEntry(str(path))
                        self.assertTrue(self.host.confirmTrashEntry(token, str(path)))
                        self.wait_idle()
                    rows = {row['path']: row for row in self.records()}
                    key = rows[str(self.paths[0])]['id']
                    other = rows[str(self.paths[1])]
                    token = self.host.prepareTrashRestore(key)
                    restore = self.host._trash.restore
                    if cause == 'restored elsewhere':
                        records, _ = self.host._trash.list()
                        restore(next(row for row in records if row['id'] == key))
                        effect = restore
                    else:
                        effect = cause('internal')
                    with patch.object(self.host._trash, 'restore', side_effect=effect) as attempts:
                        self.assertTrue(self.host.confirmTrashRestore(token, key))
                        self.wait_idle()
                        self.assertFalse(self.host.confirmTrashRestore(token, key))
                        self.assertEqual(attempts.call_count, 1)
                    cached = self.host.trashRows
                    stale = self.host.prepareTrashRestore(key)
                    other_key = other['id']
                    fresh = self.host.prepareTrashRestore(other_key)
                    self.assertTrue(self.host.confirmTrashRestore(fresh, other_key))
                    self.wait_idle()
                    if cause != 'restored elsewhere':
                        self.assertEqual([row['id'] for row in self.records()], [key])
                        fresh = self.host.prepareTrashRestore(key)
                        self.assertTrue(self.host.confirmTrashRestore(fresh, key))
                        self.wait_idle()
                    self.assertEqual([p.read_bytes() for p in self.paths], self.payloads)
                    self.assertFalse(self.records())
                    self.assertEqual(cached, [other])
                    self.assertFalse(stale)

    def test_rejected_restore_keeps_the_record_but_consumes_approval(self):
        for store in ('private', 'standard'):
            with self.subTest(store=store):
                self.assertTrue(self.host.selectTrashStore(store))
                confirm, (token, key) = self.prepare('restore')
                with patch.object(self.host._pool, 'submit', side_effect=RuntimeError('no thread')):
                    self.assertTrue(confirm(token, key))
                self.wait_idle()
                self.assertIn('시작하지 못했습니다', self.host.trashMessage)
                self.assertFalse(self.paths[0].exists())
                self.assertFalse(confirm(token, key))
                self.assertTrue(confirm(self.host.prepareTrashRestore(key), key))
                self.wait_idle()
                self.assertEqual(self.paths[0].read_bytes(), self.payloads[0])

    def test_failed_list_neither_reports_empty_nor_consumes_the_record(self):
        for store in ('private', 'standard'):
            with self.subTest(store=store):
                self.assertTrue(self.host.selectTrashStore(store))
                confirm, approval = self.prepare('put')
                self.assertTrue(confirm(*approval))
                self.wait_idle()
                record, = self.records()
                with patch.object(self.host._trash, 'list', side_effect=OSError(errno.EIO, 'internal')):
                    self.records()
                message = self.host.trashMessage
                self.assertEqual(self.records(), [record])
                key = record['id']
                self.assertTrue(self.host.confirmTrashRestore(self.host.prepareTrashRestore(key), key))
                self.wait_idle()
                self.assertEqual(self.paths[0].read_bytes(), self.payloads[0])
                self.assertIn('목록', message)
                self.assertIn('입출력', message)
                for text in ('비어', 'internal', '이동', '복원'):
                    self.assertNotIn(text, message)
