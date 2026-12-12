"""Qt bridge for explicit, single-feed refresh and local reading state."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import sqlite3
from PySide6.QtCore import Property, Signal, Slot, QUrl
from PySide6.QtGui import QDesktopServices
from .host import AppHost
from .future_delivery import FutureDelivery
from .reader_core import ReaderStore, data_path, https_url, PAGE_SIZE
from .reader_network import fetch_feed
from .reader_opml import load_opml, import_subscriptions, export_subscriptions
import xml.etree.ElementTree as ET


class ReaderHost(AppHost):
    readerChanged = Signal()
    readerStateChanged = Signal()
    readerFetched = Signal(str)

    def __init__(self, *args, reader_path=None, reader_fetcher=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        self._feeds = []
        self._status = ''
        self._local_readback_failed = False
        self._future = None
        self._job = None
        self._batch = None
        self._batch_done = self._batch_failed = self._batch_total = self._batch_truncated = 0
        self._batch_readback_failed = 0
        self._batch_cancelled = False
        self._fetcher = reader_fetcher if reader_fetcher is not None else fetch_feed
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-reader')
        self._completion = FutureDelivery(self, self._finish)
        try:
            self._store = ReaderStore(reader_path if reader_path is not None else data_path())
            self._reload()
        except (OSError, ValueError, sqlite3.Error):
            if self._store is not None:
                self._store.close()
                self._store = None
            self._status = '리더 저장소를 열 수 없습니다.'

    @Property(bool, notify=readerStateChanged)
    def readerAvailable(self):
        return self._store is not None

    @Property(bool, notify=readerStateChanged)
    def readerBusy(self):
        return self._future is not None or self._batch is not None

    @Property(bool, notify=readerStateChanged)
    def readerBatch(self):
        return self._batch is not None

    @Property(bool, notify=readerStateChanged)
    def readerBatchCanStop(self):
        return self._batch is not None and not self._batch_cancelled

    @Property(str, notify=readerStateChanged)
    def readerStatus(self):
        return self._status

    @Property(bool, notify=readerStateChanged)
    def readerRefreshRequired(self):
        return self._local_readback_failed

    @Property('QVariantList', notify=readerChanged)
    def readerFeeds(self):
        return self._feeds

    def _message(self, value):
        self._status = value
        self.readerStateChanged.emit()

    def _reload(self, *, message=None):
        self._feeds = self._store.feed_snapshot()
        recovered = self._local_readback_failed
        self._local_readback_failed = False
        if message is not None:
            self._status = message
        self.readerChanged.emit()
        if (recovered or message is not None) and self._store is not None:
            self.readerStateChanged.emit()

    @Slot(result=bool)
    def reloadReader(self):
        if self._store is None:
            return False
        try:
            message = '저장된 구독을 다시 읽었습니다.' if self._local_readback_failed and not self.readerBusy else None
            self._reload(message=message)
        except (OSError, ValueError, sqlite3.Error):
            if not self._local_readback_failed:
                self._local_readback_failed = True
                self._message('저장된 구독을 다시 읽지 못했습니다.')
            return False
        return True

    def _publish_local_write(self, message):
        # A write that returned successfully is committed. A subsequent read
        # failure must never turn it into a failed write or invite a retry.
        try:
            self._reload(message=None if self.readerBusy else message)
        except (OSError, ValueError, sqlite3.Error):
            self._local_readback_failed = True
            self._message(message + ' · 저장된 구독을 다시 읽지 못했습니다.')
        return True

    @Slot(str, str, str, result='QVariantList')
    def readerRows(self, feed, mode, query):
        if self._store is None:
            return []
        try:
            return self._store.articles(feed, mode, query)
        except (ValueError, sqlite3.Error):
            return []

    @Slot(str, str, str, bool, bool, result='QVariantList')
    def readerRowsAdvanced(self, feed, mode, query, body_search, oldest):
        if self._store is None:
            return []
        try:
            return self._store.articles(feed, mode, query, body_search, oldest)
        except (ValueError, sqlite3.Error):
            return []

    @Slot(str, str, str, bool, bool, int, result='QVariantMap')
    def readerPage(self, feed, mode, query, body_search, oldest, offset):
        if self._store is not None:
            try:
                return dict(ok=True, **self._store.article_page(feed, mode, query, body_search, oldest, offset))
            except (ValueError, sqlite3.Error):
                pass
        return dict(ok=False, rows=[], total=0, offset=0, pageSize=PAGE_SIZE)

    @Slot(str, str, str, bool, bool, result='QVariantMap')
    def readerMatchingUnread(self, feed, mode, query, body_search, oldest):
        if self._store is not None:
            try:
                ids, limited = self._store.matching_unread_ids(feed, mode, query, body_search, oldest)
                if not ids and not self.readerBusy:
                    self._message('조건에 맞는 읽지 않은 기사가 없습니다.')
                return dict(ok=True, ids=ids, limited=limited)
            except (ValueError, sqlite3.Error):
                self._message('읽지 않은 기사 목록을 확인하지 못했습니다.')
        return dict(ok=False, ids=[], limited=False)

    @Slot('QVariantList', result=bool)
    def markReaderBatch(self, ids):
        if self._store is None:
            return False
        try:
            count = self._store.mark_read_batch(list(ids))
        except (ValueError, sqlite3.Error):
            self._message('기사 상태를 저장하지 못했습니다.')
            return False
        return self._publish_local_write(f'{count}개 기사를 읽음으로 표시했습니다.')

    @Slot(str, result='QVariantMap')
    def readerDetail(self, aid):
        if self._store is None:
            return {}
        try:
            return self._store.detail(aid)
        except (ValueError, sqlite3.Error):
            return {}

    def _start(self, url, existing, *, batch=False):
        if self._store is None or self._future is not None or (self._batch is not None and not batch):
            return False
        try:
            https_url(url)
        except ValueError:
            self._message('HTTPS 피드 주소를 확인하세요. 사용자 정보·별도 포트·프래그먼트는 지원하지 않습니다.')
            return False
        # CPython may enqueue work before a failing Thread.start(). Admission
        # belongs to this exact submission, not the next successful request.
        admission = Event()
        approved = False
        fetcher = self._fetcher
        pool = self._pool

        def fetch_if_admitted():
            admission.wait()
            if not approved:
                raise RuntimeError('reader fetch not admitted')
            return fetcher(url)

        try:
            future = pool.submit(fetch_if_admitted)
            approved = True
        except (RuntimeError, OSError):
            future = None
        finally:
            admission.set()
        if future is None:
            # No accepted job is in flight. Retire the failed queue before
            # notifying observers, who may immediately retry or close.
            pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-reader')
            self._message('피드 갱신을 시작하지 못했습니다. 다시 시도하세요.')
            return False
        self._job = (url, existing)
        self._future = future
        # Delivery is queued. Install it before observers can close the host
        # or enter a nested event loop during the busy-state notification.
        self._completion.watch(future)
        self._message(f'전체 갱신 {self._batch_done + 1}/{self._batch_total}…' if batch else '피드를 가져오는 중…')
        return True

    @Slot(str, result=bool)
    def subscribeReader(self, url):
        return self._start(url.strip(), False)

    @Slot(str, result=bool)
    def refreshReader(self, feed):
        if self._store is None or self.readerBusy:
            return False
        try:
            row = next((r for r in self._store.feeds() if r['id'] == feed), None)
            return self._start(row['url'], True) if row else False
        except (ValueError, sqlite3.Error):
            self._message('구독을 읽지 못했습니다.')
            return False

    @Slot('QVariantList', result=bool)
    def refreshAllReader(self, approved_ids=None):
        if self._store is None or self.readerBusy:
            return False
        try:
            rows = self._store.feeds()
        except (OSError, ValueError, sqlite3.Error):
            self._message('구독을 읽지 못했습니다.')
            return False
        # The UI supplies exact subscription identities, not only a count.
        # Revalidate against the very rows used for dispatch: another window
        # may have imported or removed a feed without publishing a signal.
        # The no-argument Python API remains available to trusted callers.
        if approved_ids is not None and (
                not isinstance(approved_ids, (list, tuple))
                or not all(type(value) is str for value in approved_ids)
                or sorted(approved_ids) != sorted(row['id'] for row in rows)):
            self._message('구독 목록이 변경되었습니다. 다시 확인하세요.')
            return False
        urls = [row['url'] for row in rows]
        if not urls:
            return False
        self._batch = urls
        self._batch_done = self._batch_failed = self._batch_truncated = self._batch_readback_failed = 0
        self._batch_total = len(urls)
        self._batch_cancelled = False
        self._next_batch()
        return True

    def _next_batch(self):
        batch = self._batch
        if batch is None:
            return
        while batch and not self._batch_cancelled:
            url = batch.pop(0)
            if self._start(url, True, batch=True):
                return
            if self._batch is not batch:
                return  # A synchronous error observer retired this batch.
            self._batch_done += 1
            self._batch_failed += 1
        cancelled = self._batch_cancelled
        done, failed, total = self._batch_done, self._batch_failed, self._batch_total
        self._batch = None
        self._message(f'전체 갱신 {"중단" if cancelled else "완료"} · 성공 {done-failed} · 실패 {failed} · 미실행 {total-done}'
                      + (f' · 기사 한도 도달 {self._batch_truncated}개 피드' if self._batch_truncated else '')
                      + (f' · 목록 읽기 실패 {self._batch_readback_failed}개 피드' if self._batch_readback_failed else ''))

    @Slot()
    def stopReaderBatch(self):
        if self._batch is not None:
            self._batch_cancelled = True
            self._message('현재 요청이 끝나면 나머지 갱신을 중단합니다.')

    @staticmethod
    def _local_opml(url):
        if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
            raise ValueError('local path required')
        return url.toLocalFile()

    @Slot(QUrl, result=bool)
    def importReaderOpml(self, url):
        if self._store is None or self.readerBusy:
            return False
        try:
            added = import_subscriptions(self._store, load_opml(self._local_opml(url)))
        except (OSError, ValueError, ET.ParseError, sqlite3.Error):
            self._message('OPML을 가져오지 못했습니다. UTF-8, HTTPS 주소 및 최대 32개 구독 한도를 확인하세요. 기존 구독은 유지됩니다.')
            return False
        return self._publish_local_write(f'구독 {added}개 추가 · 아직 네트워크 요청을 하지 않았습니다.')

    @Slot(QUrl, result=bool)
    def exportReaderOpml(self, url):
        if self._store is None or self.readerBusy:
            return False
        try:
            durable = export_subscriptions(self._store, self._local_opml(url))
            self._message('OPML을 저장했습니다.' if durable else 'OPML은 공개됐지만 동기화 또는 정리를 확인하지 못했습니다.')
            return True
        except FileExistsError:
            self._message('같은 이름의 파일이 있습니다. 기존 파일을 덮어쓰지 않았습니다.')
        except (OSError, ValueError, sqlite3.Error):
            self._message('OPML을 저장하지 못했습니다.')
        return False

    def _finish(self):
        future = self._future
        if future is None or not future.done():
            return
        url, existing = self._job
        batch = self._batch
        failed = readback_failed = truncated = False
        try:
            title, items, truncated = future.result()
            feed = self._store.merge(url, title, items, existing=existing)
        except Exception:
            failed = True
            status = '피드를 가져오지 못했습니다. HTTPS 주소, 공개 서버, 응답 형식 및 용량을 확인하세요. 이전 기록은 유지됩니다.'
        else:
            try:
                self._reload()
            except Exception:
                # The transaction committed; a readback failure is not a
                # network or merge failure and must not prompt a duplicate fetch.
                readback_failed = True
                self._local_readback_failed = True
                status = '피드를 저장했지만 목록을 다시 읽지 못했습니다. 창을 다시 활성화하세요.'
            else:
                status = f'{len(items)}개 기사 확인' + (' · 피드의 처음 200개까지만 검사했습니다.' if truncated else '')
        # Keep the current lane busy until synchronous data/selection observers
        # finish. They may stop a batch or retire the host, but cannot start a
        # replacement that would receive the preceding job's notifications.
        if self._future is not future or self._batch is not batch:
            return
        # Only a new subscription requests selection. A refresh preserves the
        # active query, page, selection and reading mode.
        if batch is None and not existing and not failed and not readback_failed:
            self.readerFetched.emit(feed)
            if self._future is not future or self._batch is not batch:
                return
        self._future = self._job = None
        if batch is not None:
            self._batch_done += 1
            self._batch_failed += int(failed)
            self._batch_truncated += int(not failed and bool(truncated))
            self._batch_readback_failed += int(readback_failed)
            self._next_batch()
        else:
            self._message(status)

    @Slot(str, str, bool, result=bool)
    def flagReader(self, aid, field, value):
        if self._store is None:
            return False
        try:
            self._store.flag(aid, field, value)
        except (ValueError, sqlite3.Error):
            self._message('기사 상태를 저장하지 못했습니다.')
            return False
        return self._publish_local_write('기사 상태를 저장했습니다.')

    @Slot(str, result=bool)
    def removeReaderFeed(self, feed):
        if self._store is None or self.readerBusy:
            return False
        try:
            self._store.remove(feed)
        except (ValueError, sqlite3.Error):
            self._message('구독을 제거하지 못했습니다.')
            return False
        return self._publish_local_write('구독과 저장된 기사를 제거했습니다.')

    @Slot(str, str, result=bool)
    def openReaderOriginal(self, aid, confirmed_url):
        row = self.readerDetail(aid)
        try:
            if not row or row['link'] != confirmed_url:
                raise ValueError('changed-link')
            url = https_url(confirmed_url)
            if not QDesktopServices.openUrl(QUrl(url)):
                raise ValueError('open-failed')
            self._message('외부 브라우저에 열기 요청을 보냈습니다.')
            return True
        except ValueError:
            self._message('원문 주소를 열지 못했습니다.')
            return False

    def close_reader(self):
        self._completion.close()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
        self._job = None
        self._batch = None
        if self._store is not None:
            self._store.close()
            self._store = None
