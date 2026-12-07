"""Qt bridge for explicit, single-feed refresh and local reading state."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from .host import AppHost
from .reader_core import ReaderStore, data_path, https_url
from .reader_network import fetch_feed


class ReaderHost(AppHost):
    readerChanged = Signal()
    readerStateChanged = Signal()
    readerFetched = Signal(str)

    def __init__(self, *args, reader_path=None, reader_fetcher=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        self._feeds = []
        self._status = ''
        self._future = None
        self._job = None
        self._fetcher = reader_fetcher if reader_fetcher is not None else fetch_feed
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-reader')
        self._poll = QTimer(self)
        self._poll.setInterval(80)
        self._poll.timeout.connect(self._finish)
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
        return self._future is not None

    @Property(str, notify=readerStateChanged)
    def readerStatus(self):
        return self._status

    @Property('QVariantList', notify=readerChanged)
    def readerFeeds(self):
        return self._feeds

    def _message(self, value):
        self._status = value
        self.readerStateChanged.emit()

    def _reload(self):
        self._feeds = [dict(id=r['id'], title=r['title']) for r in self._store.feeds()]
        self.readerChanged.emit()

    @Slot()
    def reloadReader(self):
        if self._store is not None:
            try:
                self._reload()
            except (ValueError, sqlite3.Error):
                self._message('저장된 구독을 다시 읽지 못했습니다.')

    @Slot(str, str, str, result='QVariantList')
    def readerRows(self, feed, mode, query):
        if self._store is None:
            return []
        try:
            return self._store.articles(feed, mode, query)
        except (ValueError, sqlite3.Error):
            return []

    @Slot(str, result='QVariantMap')
    def readerDetail(self, aid):
        if self._store is None:
            return {}
        try:
            return self._store.detail(aid)
        except (ValueError, sqlite3.Error):
            return {}

    def _start(self, url, existing):
        if self._store is None or self.readerBusy:
            return False
        try:
            https_url(url)
        except ValueError:
            self._message('HTTPS 피드 주소를 확인하세요. 사용자 정보·별도 포트·프래그먼트는 지원하지 않습니다.')
            return False
        self._job = (url, existing)
        self._future = self._pool.submit(self._fetcher, url)
        self._message('피드를 가져오는 중…')
        self._poll.start()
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

    def _finish(self):
        if self._future is None or not self._future.done():
            return
        self._poll.stop()
        future, self._future = self._future, None
        url, existing = self._job
        self._job = None
        try:
            title, items, truncated = future.result()
            feed = self._store.merge(url, title, items, existing=existing)
            self._reload()
            self._message(f'{len(items)}개 기사 확인' + (' · 피드의 처음 200개까지만 검사했습니다.' if truncated else ''))
            self.readerFetched.emit(feed)
        except Exception:
            self._message('피드를 가져오지 못했습니다. HTTPS 주소, 공개 서버, 응답 형식 및 용량을 확인하세요. 이전 기록은 유지됩니다.')

    @Slot(str, str, bool, result=bool)
    def flagReader(self, aid, field, value):
        if self._store is None:
            return False
        try:
            self._store.flag(aid, field, value)
            self.readerChanged.emit()
            self._message('')
            return True
        except (ValueError, sqlite3.Error):
            self._message('기사 상태를 저장하지 못했습니다.')
            return False

    @Slot(str, result=bool)
    def removeReaderFeed(self, feed):
        if self._store is None or self.readerBusy:
            return False
        try:
            self._store.remove(feed)
            self._reload()
            self._message('구독과 저장된 기사를 제거했습니다.')
            return True
        except (ValueError, sqlite3.Error):
            self._message('구독을 제거하지 못했습니다.')
            return False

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
        self._poll.stop()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
        self._job = None
        if self._store is not None:
            self._store.close()
            self._store = None
