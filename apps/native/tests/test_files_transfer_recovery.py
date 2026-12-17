"""Exercise transfer failures through the Qt host, using generated files only."""
import errno
from unittest.mock import patch

from apps.native.files_copy import CopyCancelled, copy_file
from apps.native.files_move import move_file
from apps.native.tests.test_files_host_workflows import FilesHostTestCase


class FilesTransferRecoveryTests(FilesHostTestCase):
    def setUp(self):
        super().setUp()
        # Only explicit post-operation snapshots should settle these tests.
        self.host.setAutoRefreshBlocked(True)
        self.second = self.left / '두 번째.txt'
        self.third = self.left / 'third.txt'
        self.folder = self.left / 'project'
        self.folder.mkdir()
        (self.folder / 'leaf').write_bytes(b'leaf')
        self.second.write_bytes(b'second')
        self.third.write_bytes(b'third')
        self.host.refreshFiles()
        self.wait_idle()
        self.host.openSplit(str(self.right))
        self.wait_idle()

    def stage_batch(self, *paths):
        self.assertTrue(self.host.setCopySelectionMode(True))
        for path in paths:
            self.assertTrue(self.host.toggleCopySelection(str(path)))
        self.assertTrue(self.host.copySelected())

    def destination(self):
        self.host.openDirectory(str(self.right))
        self.wait_idle()
        self.assertEqual(self.host.currentPath, str(self.right))

    def between(self, path, *, move=True):
        token = self.host.prepareBetween(str(path), str(path.parent) == self.host.splitPath, move)
        self.assertTrue(token)
        self.assertTrue(self.host.confirmBetween(token))
        self.assertFalse(self.host.clearCopy(), 'a running operation is not a staged selection')
        self.wait_idle()
        self.assertFalse(self.host.confirmBetween(token))

    def check_storage_error(self, cause):
        message = self.host.copyMessage
        self.assertIn(cause, message)
        self.assertIn('양쪽 폴더를 확인하세요', message)
        self.assertNotIn('원본은 그대로', message)
        self.assertNotIn('다시 시도', message)
        self.assertNotIn(str(self.root), message)
        self.assertLess(self.host.copyPercent, 100)

    def test_file_and_folder_staging_failures_leave_no_partial_destination(self):
        for source, code, reason in ((self.source, errno.EDQUOT, '저장 할당량을 초과했습니다'),
                                     (self.folder, errno.ENOSPC, '저장 공간이 부족합니다')):
            with self.subTest(source=source.name):
                self.host.goHome()
                self.wait_idle()
                self.assertTrue(self.host.copyEntry(str(source)))
                self.destination()
                with patch('apps.native.files_copy._copy_payload',
                           side_effect=OSError(code, str(self.root))):
                    self.assertTrue(self.host.pasteEntry())
                    self.wait_idle()
                self.check_storage_error(reason)
                self.assertEqual(list(self.right.iterdir()), [])
                self.assertEqual(self.source.read_bytes(), b'scene data')
                self.assertEqual((self.folder / 'leaf').read_bytes(), b'leaf')

    def test_read_only_move_is_not_retried_with_old_token(self):
        self.assertTrue(self.host.cutEntry(str(self.source)))
        self.destination()
        token = self.host.prepareMove()
        self.assertTrue(token)
        with patch('apps.native.files_move._rename_noreplace',
                   side_effect=OSError(errno.EROFS, str(self.root))):
            self.assertTrue(self.host.confirmMove(token))
            self.wait_idle()
        self.check_storage_error('읽기 전용 저장소입니다')
        self.assertFalse(self.host.confirmMove(token))
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertEqual(list(self.right.iterdir()), [])

    def test_split_copy_and_move_distinguish_storage_failures(self):
        with patch('apps.native.files_copy._copy_payload',
                   side_effect=OSError(errno.ENOSPC, str(self.root))):
            self.between(self.source, move=False)
        self.check_storage_error('저장 공간이 부족합니다')
        with patch('apps.native.files_move._rename_noreplace',
                   side_effect=OSError(errno.EDQUOT, str(self.root))):
            self.between(self.source)
        self.check_storage_error('저장 할당량을 초과했습니다')
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertEqual(list(self.right.iterdir()), [])

    def start_batch(self):
        self.stage_batch(self.source, self.second, self.third)
        self.destination()
        self.assertTrue(self.host.pasteEntry())
        self.wait_idle()
        self.assertFalse(self.host.copySourcePath)
        self.assertFalse(self.host.pasteEntry(), 'a partially published batch must not replay')
        self.assertEqual((self.right / self.source.name).read_bytes(), b'scene data')
        self.assertFalse((self.right / self.third.name).exists())
        self.assertEqual(self.second.read_bytes(), b'second')

    def test_quota_after_publication_does_not_count_uncertain_item_as_complete(self):
        def publish_then_fail(path, *args, **kwargs):
            clean = copy_file(path, *args, **kwargs)
            if path == str(self.second):
                raise OSError(errno.EDQUOT, str(self.root))
            return clean

        with patch('apps.native.files_batch_copy.copy_file', side_effect=publish_then_fail):
            self.start_batch()
        self.assertEqual((self.right / self.second.name).read_bytes(), b'second')
        self.assertIn('저장 할당량을 초과했습니다', self.host.copyMessage)
        self.assertIn('파일 상태 확인 필요', self.host.copyMessage)
        self.assertIn('완료 1개 · 미시도 1개 · 중단 항목 1개', self.host.copyMessage)
        self.assertNotIn(str(self.root), self.host.copyMessage)
        self.assertLess(self.host.copyPercent, 100)
        self.check_no_recovery()

    def test_batch_collision_does_not_replace_or_mislabel_existing_file(self):
        target = self.right / self.second.name
        target.write_bytes(b'original')
        self.start_batch()
        self.assertEqual(target.read_bytes(), b'original')
        self.assertIn('이름 충돌로 중단 (덮어쓰지 않음)', self.host.copyMessage)
        self.assertIn('완료 1개 · 미시도 1개 · 중단 항목 1개', self.host.copyMessage)
        token = self.recovery_token('batch', self.third, self.right)
        with patch('apps.native.files_batch_copy.copy_file', wraps=copy_file) as copied:
            self.confirm_once(token)
        self.assertEqual([call.args[0] for call in copied.call_args_list], [str(self.third)])
        self.assertEqual((self.right / self.source.name).read_bytes(), b'scene data')
        self.assertEqual(target.read_bytes(), b'original')
        self.assertEqual((self.right / self.third.name).read_bytes(), b'third')
        self.assertFalse(self.host.pasteEntry())

    def test_batch_warning_counts_published_item_without_false_stop(self):
        def published_with_warning(*args, **kwargs):
            copy_file(*args, **kwargs)
            return False

        with patch('apps.native.files_batch_copy.copy_file', side_effect=published_with_warning):
            self.start_batch()
        self.assertIn('저장 동기화 또는 임시 데이터 정리 확인 필요', self.host.copyMessage)
        self.assertIn('완료 1개 · 미시도 2개', self.host.copyMessage)
        self.assertNotIn('중단 항목', self.host.copyMessage)
        self.check_no_recovery()
        self.assertFalse((self.right / self.second.name).exists())

    def test_clear_each_kind_revokes_ordinary_and_split_approvals_without_writing(self):
        for kind in ('copy', 'cut', 'folder', 'batch'):
            with self.subTest(kind=kind):
                self.host.goHome()
                self.wait_idle()
                if kind == 'batch':
                    self.stage_batch(self.source, self.second)
                elif kind == 'cut':
                    self.assertTrue(self.host.cutEntry(str(self.source)))
                else:
                    path = self.folder if kind == 'folder' else self.source
                    self.assertTrue(self.host.copyEntry(str(path)))
                self.assertTrue(self.host.copySourcePath)
                if kind in ('copy', 'cut'):
                    self.destination()
                    token = self.host.prepareMove() if kind == 'cut' else self.host.prepareCopy()
                else:
                    token = self.host.prepareBetween(str(self.third), False, True)
                self.assertTrue(token)
                self.assertTrue(self.host.clearCopy())
                self.assertFalse(self.host.copySourcePath)
                self.assertFalse(self.host.cutMode)
                self.assertFalse(self.host.clearCopy())
                if kind == 'cut':
                    self.assertFalse(self.host.confirmMove(token))
                elif kind == 'copy':
                    self.assertFalse(self.host.confirmCopy(token, str(self.source), str(self.right)))
                else:
                    self.assertFalse(self.host.confirmBetween(token))
                self.assertFalse(self.host.pasteEntry())
                self.assertEqual(list(self.right.iterdir()), [])
                self.assertEqual(self.third.read_bytes(), b'third')

    def test_failed_split_submission_does_not_restore_prior_paste_approval(self):
        self.assertTrue(self.host.copyEntry(str(self.source)))
        self.destination()
        self.host.openSplit(str(self.left))
        self.wait_idle()
        token = self.host.prepareCopy()
        self.assertTrue(token)
        # No worker means no new snapshot to invalidate the previous approval.
        with patch.object(self.host._pool, 'submit', side_effect=RuntimeError('no worker')):
            self.between(self.third)
        self.assertIn('시작하지 못했습니다', self.host.copyMessage)
        self.assertEqual(self.host.copySourcePath, str(self.source))
        self.assertFalse(self.host.confirmCopy(token, str(self.source), str(self.right)))
        self.assertEqual(list(self.right.iterdir()), [])

    def test_unrelated_split_move_preserves_copy_and_cut_in_both_directions(self):
        self.assertTrue(self.host.copyEntry(str(self.source)))
        self.between(self.third)
        target = self.right / self.third.name
        self.assertEqual(target.read_bytes(), b'third')
        self.assertEqual(self.host.copySourcePath, str(self.source))
        self.assertFalse(self.host.cutMode)
        self.assertTrue(self.host.cutEntry(str(self.second)))
        self.between(target)
        self.assertEqual(self.third.read_bytes(), b'third')
        self.assertEqual(self.host.copySourcePath, str(self.second))
        self.assertTrue(self.host.cutMode)
        self.destination()
        self.assertTrue(self.host.confirmMove(self.host.prepareMove()))
        self.wait_idle()
        self.assertEqual((self.right / self.second.name).read_bytes(), b'second')
        self.assertFalse(self.second.exists())

    def test_preserved_batch_can_be_pasted_only_when_independent(self):
        self.stage_batch(self.source, self.second)
        self.between(self.third)
        self.assertEqual((self.right / self.third.name).read_bytes(), b'third')
        self.destination()
        self.assertTrue(self.host.pasteEntry())
        self.wait_idle()
        self.assertEqual((self.right / self.source.name).read_bytes(), b'scene data')
        self.assertEqual((self.right / self.second.name).read_bytes(), b'second')

    def test_moving_second_batch_item_retires_whole_plan(self):
        self.stage_batch(self.source, self.second)
        self.between(self.second)
        self.assertEqual((self.right / self.second.name).read_bytes(), b'second')
        self.assertFalse(self.host.copySourcePath)
        self.assertFalse(self.host.pasteEntry())

    def test_hardlink_alias_is_not_an_unrelated_move(self):
        alias = self.left / 'alias'
        alias.hardlink_to(self.source)
        self.host.refreshFiles()
        self.wait_idle()
        self.assertTrue(self.host.cutEntry(str(self.source)))
        # On collision neither inode stamp changes. Matching only the
        # refreshed path would accidentally keep this related selection.
        target = self.right / alias.name
        target.write_bytes(b'original')
        self.between(alias)
        self.assertIn('덮어쓰지 않았습니다', self.host.copyMessage)
        self.assertTrue(alias.samefile(self.source))
        self.assertEqual(target.read_bytes(), b'original')
        self.assertFalse(self.host.copySourcePath)
        self.assertFalse(self.host.cutMode)

    def test_changed_source_cannot_be_readopted_from_refreshed_snapshot(self):
        self.assertTrue(self.host.copyEntry(str(self.source)))
        replacement = self.root / 'other'
        replacement.write_bytes(b'replacement')
        replacement.replace(self.source)
        self.between(self.third)
        self.assertEqual((self.right / self.third.name).read_bytes(), b'third')
        self.assertFalse(self.host.copySourcePath)
        self.assertFalse(self.host.pasteEntry())

    def test_moving_a_descendant_retires_the_staged_folder(self):
        self.assertTrue(self.host.copyEntry(str(self.folder)))
        self.host.openSplit(str(self.folder))
        self.wait_idle()
        self.between(self.folder / 'leaf')
        self.assertEqual((self.left / 'leaf').read_bytes(), b'leaf')
        self.assertFalse(self.host.copySourcePath)

    def check_no_recovery(self):
        self.assertFalse(self.host.copyRecovery)
        self.assertFalse(self.host.prepareCopyRecovery())

    def recovery_token(self, kind, path, destination, *, count=1, split=False):
        offer = self.host.copyRecovery
        self.assertEqual(offer['kind'], kind)
        self.assertEqual(offer['source'], str(path))
        self.assertEqual(offer['destination'], str(destination))
        self.assertEqual(offer['count'], count)
        self.assertEqual(offer['split'], split)
        token = self.host.prepareCopyRecovery()
        self.assertTrue(token)
        return token

    def confirm_once(self, token):
        self.assertTrue(self.host.confirmCopyRecovery(token))
        self.wait_idle()
        self.check_no_recovery()
        self.assertFalse(self.host.confirmCopyRecovery(token))

    def ordinary_move(self):
        self.assertTrue(self.host.cutEntry(str(self.source)))
        self.destination()
        token = self.host.prepareMove()
        self.assertTrue(token)
        self.assertTrue(self.host.confirmMove(token))
        self.wait_idle()
        return token

    def refused_move(self):
        with patch('apps.native.files_move._rename_noreplace',
                   side_effect=OSError(errno.EXDEV, str(self.root))) as rename:
            token = self.ordinary_move()
        rename.assert_called_once()
        self.assertNotIn(str(self.root), self.host.copyMessage)
        self.assertFalse(self.host.pasteEntry())
        self.assertFalse(self.host.confirmCopyRecovery(token))
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertEqual(list(self.right.iterdir()), [])
        return self.recovery_token('move', self.source, self.right)

    def test_cross_device_move_requires_fresh_consent_and_only_copies(self):
        cancelled = self.refused_move()
        self.host.cancelCopyRecovery(cancelled)
        self.assertFalse(self.host.confirmCopyRecovery(cancelled))
        token = self.recovery_token('move', self.source, self.right)
        self.assertNotEqual(token, cancelled)
        self.assertEqual(list(self.right.iterdir()), [])
        self.confirm_once(token)
        self.assertFalse(self.host.cutMode)
        self.assertFalse(self.host.copySourcePath)
        target = self.right / self.source.name
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertEqual(target.read_bytes(), b'scene data')
        self.assertFalse(target.samefile(self.source))

    def test_split_reverse_cross_device_recovery_preserves_an_unrelated_cut(self):
        source = self.right / '오른쪽.txt'
        source.write_bytes(b'right')
        self.host.refreshSplit()
        self.wait_idle()
        self.assertTrue(self.host.cutEntry(str(self.second)))
        with patch('apps.native.files_move._rename_noreplace', side_effect=OSError(errno.EXDEV, '')):
            self.between(source)
        token = self.recovery_token('move', source, self.left, split=True)
        target = self.left / source.name
        self.assertFalse(target.exists())
        self.confirm_once(token)
        self.assertEqual(source.read_bytes(), b'right')
        self.assertEqual(target.read_bytes(), b'right')
        self.assertIn(str(target), [row['path'] for row in self.host.rows])
        self.assertTrue(self.host.cutMode)
        self.assertEqual(self.host.copySourcePath, str(self.second))

    def test_unclassified_exdev_after_publication_never_offers_a_copy(self):
        def move_then_fail(*args, **kwargs):
            move_file(*args, **kwargs)
            raise OSError(errno.EXDEV, str(self.root))

        with patch('apps.native.files_host.move_file', side_effect=move_then_fail):
            self.ordinary_move()
        self.assertFalse(self.source.exists())
        self.assertEqual((self.right / self.source.name).read_bytes(), b'scene data')
        self.assertNotIn('원본을 삭제하지 않았습니다', self.host.copyMessage)
        self.check_no_recovery()

    def test_recovery_never_overwrites_destination_created_after_approval(self):
        token = self.refused_move()
        target = self.right / self.source.name
        target.write_bytes(b'foreign')
        self.confirm_once(token)
        self.assertEqual(target.read_bytes(), b'foreign')
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertLess(self.host.copyPercent, 100)

    def test_recovery_does_not_adopt_a_replaced_destination_directory(self):
        token = self.refused_move()
        retired = self.root / 'retired'
        self.right.rename(retired)
        self.right.mkdir()
        self.confirm_once(token)
        self.assertEqual(list(retired.iterdir()), [])
        self.assertEqual(list(self.right.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'scene data')

    def test_move_recovery_cannot_copy_a_same_name_replacement(self):
        token = self.refused_move()
        retired = self.root / 'retired'
        self.source.rename(retired)
        self.source.write_bytes(b'other data')
        self.confirm_once(token)
        self.assertEqual(list(self.right.iterdir()), [])
        self.assertEqual(retired.read_bytes(), b'scene data')
        self.assertEqual(self.source.read_bytes(), b'other data')

    def test_dismiss_invalidates_approval_without_copying(self):
        token = self.refused_move()
        self.assertTrue(self.host.dismissCopyRecovery())
        self.assertFalse(self.host.confirmCopyRecovery(token))
        self.check_no_recovery()
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertEqual(list(self.right.iterdir()), [])

    def test_navigation_revokes_move_recovery(self):
        token = self.refused_move()
        self.host.goHome()
        self.wait_idle()
        self.destination()
        self.assertFalse(self.host.confirmCopyRecovery(token))
        self.check_no_recovery()
        self.assertEqual(list(self.right.iterdir()), [])

    def test_interrupted_batch_excludes_the_stopped_file_and_keeps_order(self):
        self.stage_batch(self.source, self.third, self.second)
        self.destination()
        with patch('apps.native.files_batch_copy.copy_file', side_effect=CopyCancelled()):
            self.assertTrue(self.host.pasteEntry())
            self.wait_idle()
        self.assertFalse(self.host.pasteEntry())
        token = self.recovery_token('batch', self.third, self.right, count=2)
        self.assertEqual(self.host.copyRecovery['names'], [self.third.name, self.second.name])
        self.assertEqual(list(self.right.iterdir()), [])
        with patch('apps.native.files_batch_copy.copy_file', wraps=copy_file) as copied:
            self.confirm_once(token)
        self.assertEqual([call.args[0] for call in copied.call_args_list],
                         [str(self.third), str(self.second)])
        self.assertEqual((self.right / self.third.name).read_bytes(), b'third')
        self.assertEqual((self.right / self.second.name).read_bytes(), b'second')
        self.assertFalse((self.right / self.source.name).exists())
        self.assertFalse(self.host.pasteEntry())

    def test_remaining_batch_rechecks_source_instead_of_recapturing_by_name(self):
        (self.right / self.second.name).write_bytes(b'original')
        self.start_batch()
        token = self.recovery_token('batch', self.third, self.right)
        foreign = self.root / 'replacement'
        foreign.write_bytes(b'other')
        foreign.replace(self.third)
        self.confirm_once(token)
        self.assertFalse((self.right / self.third.name).exists())
        self.assertEqual(self.third.read_bytes(), b'other')
        self.assertEqual((self.right / self.second.name).read_bytes(), b'original')
        self.assertEqual((self.right / self.source.name).read_bytes(), b'scene data')

    def test_file_size_limit_is_distinct_from_disk_full_and_never_retried(self):
        with patch('apps.native.files_copy._copy_payload',
                   side_effect=OSError(errno.EFBIG, str(self.root))):
            self.between(self.source, move=False)
        self.check_storage_error('파일 크기 제한을 초과했습니다')
        self.assertNotIn('저장 공간이 부족합니다', self.host.copyMessage)
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertEqual(list(self.right.iterdir()), [])
        self.check_no_recovery()

        def fail_second(path, *args, **kwargs):
            if path == str(self.second):
                raise OSError(errno.EFBIG, str(self.root))
            return copy_file(path, *args, **kwargs)

        with patch('apps.native.files_batch_copy.copy_file', side_effect=fail_second):
            self.start_batch()
        self.assertIn('파일 크기 제한을 초과했습니다', self.host.copyMessage)
        self.assertNotIn('저장 공간이 부족합니다', self.host.copyMessage)
        self.assertNotIn(str(self.root), self.host.copyMessage)
        self.assertFalse((self.right / self.second.name).exists())
        self.check_no_recovery()

    def test_late_cancel_suppresses_split_offer_before_queued_delivery(self):
        token = self.host.prepareBetween(str(self.source), False, True)
        with patch('apps.native.files_move._rename_noreplace', side_effect=OSError(errno.EXDEV, '')):
            self.assertTrue(self.host.confirmBetween(token))
            # The worker has returned, but the owner thread has not yet
            # dispatched its completion. A cancellation can still arrive.
            self.host._future.result(timeout=5)
            self.host.cancelCopy()
            self.assertTrue(self.host.copyCancelPending)
            self.wait_idle()
        self.check_no_recovery()
        self.assertEqual(self.source.read_bytes(), b'scene data')
        self.assertEqual(list(self.right.iterdir()), [])
