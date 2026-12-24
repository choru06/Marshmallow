"""Archive admission and completion ownership, including real executor failure."""
from concurrent.futures import Future
import errno
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
import zipfile
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtCore import QUrl
except ImportError:
    QGuiApplication = None


@unittest.skipIf(QGuiApplication is None, 'PySide6 runtime required')
class ArchiveAdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        from apps.native import archive_host
        self.module = archive_host
        self.host = archive_host.ArchiveHost()
        self.addCleanup(self.host.close_archive)

    def test_rejected_archive_never_creates_file_after_recovery(self):
        host = self.host
        with TemporaryDirectory() as directory:
            root = Path(directory)
            host._source, host._expected = str(root / 'source'), (1, 2)
            host._destination, host._destination_id = directory, (1, 3)

            def create(source, expected, destination, dest_id, name, *args, **kwargs):
                (root / name).write_text('created')
                return True

            with patch.object(self.module, 'create_zip', side_effect=create) as worker:
                with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
                    self.assertFalse(host.runArchive('rejected.zip', False))
                self.assertFalse(host.archiveBusy)
                self.assertTrue(host.archiveReady)
                self.assertFalse(host._poll.isActive())
                self.assertIn('시작하지 못했습니다', host.archiveStatus)
                worker.assert_not_called()
                self.assertTrue(host.runArchive('accepted.zip', False))
                host._future.result(timeout=5)
                host._finish()
                self.assertFalse((root / 'rejected.zip').exists())
                self.assertTrue((root / 'accepted.zip').exists())
                worker.assert_called_once()

    def test_failed_inspection_cannot_authorize_extraction(self):
        host = self.host
        host.setArchiveMode('extract')
        with patch.object(self.module, 'capture', return_value=(1, 2)), \
                patch.object(self.module, 'inspect_zip', return_value={'count': 1}) as worker:
            url = QUrl.fromLocalFile('/fixture/source.zip')
            with patch.object(Thread, 'start', side_effect=OSError('no thread')):
                self.assertFalse(host.chooseArchiveSource(url))
            self.assertIsNone(host._expected)
            self.assertFalse(host.archiveReady)
            self.assertEqual(host.archiveCatalog, {})
            worker.assert_not_called()
            self.assertTrue(host.chooseArchiveSource(url))
            host._future.result(timeout=5)
            host._finish()
            self.assertEqual(host.archiveCatalog, {'count': 1})
            worker.assert_called_once()

    def test_cancelled_completed_inspection_cannot_authorize_extraction(self):
        host = self.host
        host.setArchiveMode('extract')
        future = Future()
        future.set_result(((1, 2), {'count': 1}))
        host._future, host._kind = future, 'inspect'
        host._destination_id = (1, 3)
        host.cancelArchive()
        host._finish()
        self.assertIsNone(host._expected)
        self.assertEqual(host.archiveCatalog, {})
        self.assertFalse(host.archiveReady)
        self.assertIn('중단', host.archiveStatus)

    def test_reentrant_verify_keeps_new_status(self):
        host = self.host
        host.setArchiveMode('extract')
        host._source = '/fixture/source.zip'
        future = Future()
        future.set_result(((1, 2), {'count': 1}))
        host._future, host._kind = future, 'inspect'
        started = []
        host.archiveCatalogChanged.connect(lambda: started.append(host.verifyArchive()))
        with patch.object(self.module, 'verify_zip', return_value=1):
            host._finish()
            self.assertEqual(started, [True])
            self.assertTrue(host.archiveBusy)
            self.assertIn('CRC 검사 중', host.archiveStatus)
            host._future.result(timeout=5)
            host._finish()
        self.assertTrue(host.archiveVerified)

    def test_close_during_busy_publication_does_not_restart_poll(self):
        host = self.host
        observed = []

        def close_when_busy():
            if host.archiveBusy:
                observed.append(host._completion._future is host._future and host._poll.isActive())
                host.close_archive()

        host.archiveChanged.connect(close_when_busy)
        self.assertTrue(host._start('operation', lambda: True))
        self.assertEqual(observed, [True])
        self.assertFalse(host._poll.isActive())
        self.assertFalse(host.archiveBusy)
        self.assertFalse(host._start('operation', lambda: True))

    def test_late_cancel_keeps_committed_operation_result(self):
        host = self.host
        future = Future()
        future.set_result(True)
        host._future, host._kind = future, 'operation'
        host.cancelArchive()
        host._finish()
        self.assertEqual(host.archiveStatus, '작업 완료')

    def test_source_reset_notification_cannot_overwrite_nested_choice(self):
        host = self.host
        host._catalog = {'count': 1}
        host._source, host._expected = '/fixture/old', (1, 2)
        nested = []

        def choose_other():
            nested.append(host.chooseArchiveSource(QUrl.fromLocalFile('/fixture/other')))

        host.archiveCatalogChanged.connect(choose_other)
        with patch.object(self.module, 'capture', return_value=(1, 3)):
            self.assertTrue(host.chooseArchiveSource(QUrl.fromLocalFile('/fixture/outer')))
        self.assertEqual(nested, [True])
        self.assertEqual(host.archiveSource, '/fixture/other')
        self.assertEqual(host._expected, (1, 3))

    def test_cancelled_completed_crc_is_not_marked_verified(self):
        host = self.host
        host.setArchiveMode('extract')
        host._expected = (1, 2)
        future = Future()
        future.set_result(1)
        host._future, host._kind = future, 'verify'
        host.cancelArchive()
        host._finish()
        self.assertFalse(host.archiveVerified)
        self.assertIn('중단', host.archiveStatus)

    def _wait_archive(self):
        from PySide6.QtTest import QTest
        for _ in range(250):
            if not self.host.archiveBusy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.archiveBusy, self.host.archiveStatus)
        self.assertFalse(self.host._poll.isActive())

    def _storage_fixture(self, root, extract=False):
        source = root / ('한글 문서.zip' if extract else '한글 문서.txt')
        data = b'generated archive test content'
        if extract:
            with zipfile.ZipFile(source, 'w') as archive:
                archive.writestr('문서.txt', data)
            self.host.setArchiveMode('extract')
        else:
            source.write_bytes(data)
        destination = root / '저장 폴더'
        destination.mkdir()
        self.assertTrue(self.host.chooseArchiveDestination(QUrl.fromLocalFile(str(destination))))
        return source, destination

    @staticmethod
    def _storage_error(code, source):
        return OSError(code, 'private fixture detail', str(source))

    def _check_storage_status(self, description, source):
        status = self.host.archiveStatus
        self.assertIn(description, status)
        self.assertNotIn('private fixture detail', status)
        self.assertNotIn(source.name, status)
        self.assertNotIn('작업 완료', status)

    def test_operation_reports_storage_reason_without_automatic_retry(self):
        from PySide6.QtTest import QTest
        errors = (
            (errno.ENOSPC, '저장 공간이 부족합니다'),
            (errno.EDQUOT, '저장 할당량을 초과했습니다'),
            (errno.EFBIG, '파일 크기 제한을 초과했습니다'),
            (errno.EROFS, '읽기 전용 저장소입니다'),
            (errno.ENODEV, '저장 장치를 사용할 수 없습니다'),
            (errno.ENXIO, '저장 장치를 사용할 수 없습니다'),
            (errno.EIO, '저장소 입출력 오류가 발생했습니다'),
            (errno.EACCES, '파일 접근 권한이 부족합니다'),
            (errno.EPERM, '작업 권한이 부족합니다'),
            (errno.EINVAL, '경로, 권한, 원본 변경, ZIP 형식 및 용량 한도'),
        )
        host = self.host
        with TemporaryDirectory() as directory:
            source, dest = self._storage_fixture(Path(directory))
            original = source.read_bytes()
            self.assertTrue(host.chooseArchiveSource(QUrl.fromLocalFile(str(source))))
            for code, reason in errors:
                with self.subTest(errno=code), patch.object(self.module, 'create_zip',
                        side_effect=self._storage_error(code, source)) as create:
                    self.assertTrue(host.runArchive('출력.zip', False))
                    self._wait_archive()
                    self._check_storage_status(reason, source)
                    if code != errno.EINVAL:
                        self.assertTrue(host.archiveStatus.startswith(reason))
                        self.assertIn('결과를 확인하세요', host.archiveStatus)
                    self.assertIn('자동 재시도하지 마세요', host.archiveStatus)
                    # Allow any queued completion or polling turn to run.
                    QTest.qWait(90)
                    create.assert_called_once()
                    self.assertTrue(host.archiveReady)
                    self.assertFalse(host.archiveVerified)
                    self.assertEqual(host.archiveSource, str(source))
                    self.assertEqual(host.archiveDestination, str(dest))
                    self.assertEqual(list(dest.iterdir()), [])
            self.assertEqual(source.read_bytes(), original)

    def test_inspection_and_verification_storage_errors_do_not_publish_read_results(self):
        host = self.host
        with TemporaryDirectory() as directory:
            source, dest = self._storage_fixture(Path(directory), extract=True)
            original = source.read_bytes()
            url = QUrl.fromLocalFile(str(source))

            for code, reason in ((errno.ENODEV, '저장 장치를 사용할 수 없습니다'),
                                 (errno.EEXIST, '원본 파일을 확인하세요')):
                with self.subTest(inspect=code), patch.object(self.module, 'inspect_zip',
                        side_effect=self._storage_error(code, source)) as inspect:
                    self.assertTrue(host.chooseArchiveSource(url))
                    self._wait_archive()
                    inspect.assert_called_once()
                    self.assertIn('ZIP 목록 검사 실패', host.archiveStatus)
                    self._check_storage_status(reason, source)
                    self.assertNotIn('덮어쓰', host.archiveStatus)
                    self.assertFalse(host.archiveReady)
                    self.assertFalse(host.archiveVerified)
                    self.assertEqual(host.archiveCatalog, {})
                    self.assertFalse(host.verifyArchive())

            self.assertTrue(host.chooseArchiveSource(url))
            self._wait_archive()
            self.assertTrue(host.archiveReady)
            catalog = host.archiveCatalog
            self.assertEqual(catalog['count'], 1)
            self.assertTrue(host.verifyArchive())
            self._wait_archive()
            self.assertTrue(host.archiveVerified)
            for code, reason in ((errno.EIO, '저장소 입출력 오류가 발생했습니다'),
                                 (errno.EEXIST, '원본 파일을 확인하세요')):
                with self.subTest(verify=code), patch.object(self.module, 'verify_zip',
                        side_effect=self._storage_error(code, source)) as verify:
                    self.assertTrue(host.verifyArchive())
                    self._wait_archive()
                    verify.assert_called_once()
                    self.assertIn('ZIP 무결성 검사 실패', host.archiveStatus)
                    self._check_storage_status(reason, source)
                    self.assertNotIn('덮어쓰', host.archiveStatus)
                    self.assertFalse(host.archiveVerified)
                    self.assertTrue(host.archiveReady)
                    self.assertEqual(host.archiveCatalog, catalog)
            self.assertEqual(list(dest.iterdir()), [])
            self.assertEqual(source.read_bytes(), original)

    def test_space_failure_leaves_clean_destination_and_allows_explicit_retry(self):
        from apps.native import archive_zip
        host = self.host
        with TemporaryDirectory() as directory:
            source, dest = self._storage_fixture(Path(directory))
            original = source.read_bytes()
            self.assertTrue(host.chooseArchiveSource(QUrl.fromLocalFile(str(source))))

            def fail_after_partial_write(src, dst, size, cancel, report):
                dst.write(src.read(min(4, size)))
                raise self._storage_error(errno.ENOSPC, source)

            with patch.object(archive_zip, '_transfer', side_effect=fail_after_partial_write) as transfer:
                self.assertTrue(host.runArchive('결과.zip', False))
                self._wait_archive()
                transfer.assert_called_once()
            self._check_storage_status('저장 공간이 부족합니다', source)
            self.assertEqual(list(dest.iterdir()), [])
            self.assertTrue(host.archiveReady)
            self.assertTrue(host.runArchive('결과.zip', False))
            self._wait_archive()
            self.assertEqual(host.archiveStatus, '작업 완료')
            with zipfile.ZipFile(dest / '결과.zip') as archive:
                self.assertEqual(archive.read(source.name), original)
            self.assertEqual(source.read_bytes(), original)

    def test_cancel_collision_and_unconfirmed_publication_stay_distinct(self):
        from contextlib import contextmanager
        from apps.native import archive_zip
        from apps.native.notes_store import NotesError

        host = self.host
        with TemporaryDirectory() as directory:
            source, dest = self._storage_fixture(Path(directory))
            self.assertTrue(host.chooseArchiveSource(QUrl.fromLocalFile(str(source))))
            with patch.object(self.module, 'create_zip', side_effect=self.module.CopyCancelled('fixture')):
                self.assertTrue(host.runArchive('결과.zip', False))
                self._wait_archive()
            self.assertIn('중단했습니다', host.archiveStatus)
            self.assertEqual(list(dest.iterdir()), [])

            publish = archive_zip.publish_new_file

            @contextmanager
            def unconfirmed(*args, **kwargs):
                with publish(*args, **kwargs) as stream:
                    yield stream
                raise NotesError('export-sync-failed')

            with patch.object(archive_zip, 'publish_new_file', unconfirmed):
                self.assertTrue(host.runArchive('결과.zip', False))
                self._wait_archive()
            self.assertIn('결과는 공개됐지만', host.archiveStatus)
            self.assertIn('자동 재시도하지 마세요', host.archiveStatus)
            target = dest / '결과.zip'
            before = target.read_bytes()
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(archive.read(source.name), source.read_bytes())
            # Stored mode would change the bytes if the collision overwrote the ZIP.
            self.assertTrue(host.runArchive(target.name, True))
            self._wait_archive()
            self.assertIn('기존 파일은 덮어쓰지 않았습니다', host.archiveStatus)
            self.assertEqual(target.read_bytes(), before)
