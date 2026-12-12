"""Qt host for an in-memory PDF page arrangement. Original documents are read-only."""
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Property, Signal, Slot, QUrl, Qt
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider
from pypdfium2 import PdfiumError

from .host import AppHost
from .future_delivery import FutureDelivery
from .notes_files import read_regular_file, publish_new_file
from .notes_store import NotesError
from .pdf_core import MAX_BYTES, load_document, append_document, search_pages, export_pdf_checked, page_indices, SearchCache
from .pdf_render_cache import PageRenderCache
from .photo_history import EditHistory


class PageImages(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.cache = PageRenderCache()

    def requestImage(self, image_id, size, requested_size):
        image = QImage()
        try:
            kind, revision, index = image_id.split('/')
            if kind not in ('page', 'thumb'):
                raise ValueError('image-kind')
            image = QImage.fromData(self.cache.render(int(revision), int(index),
                                                      160 if kind == 'thumb' else 1600), 'PNG')
        except (IndexError, ValueError, OSError, PdfiumError, OverflowError):
            pass
        if image.isNull():
            # Broken or stale pages display a neutral placeholder.
            image = QImage(1, 1, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


def _local_pdf_path(url):
    # isLocalFile() checks the scheme, not the authority or path absoluteness.
    if (not url.isValid() or not url.isLocalFile() or url.authority()
            or url.hasQuery() or url.hasFragment()):
        raise ValueError('invalid local PDF path')
    raw = url.toLocalFile()
    if not raw.startswith('/') or raw.startswith('//') or '\0' in raw:
        raise ValueError('invalid local PDF path')
    return Path(raw)


class PdfHost(AppHost):
    changed = Signal()
    pagesChanged = Signal()
    selectedChanged = Signal()
    searchChanged = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.images = PageImages()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-pdf')
        self._completion = FutureDelivery(self, self._finish)
        self._future = None
        self._done = None
        self._closed = False
        self._documents = ()
        self._pages = ()
        self._index = -1
        self._revision = 0
        self._dirty = False
        self._saved_layout = ((), ())
        self._history = EditHistory(((), (), -1), limit=32)
        self._search_cache = SearchCache()
        self._matches = []
        self._match_cursor = -1
        self._status = 'PDF를 열어 문서를 읽어 보세요.'

    @Property(bool, notify=changed)
    def busy(self):
        return self._future is not None

    @Property(bool, notify=changed)
    def dirty(self):
        return self._dirty

    @Property(bool, notify=changed)
    def canUndo(self):
        return not self.busy and self._history.can_undo

    @Property(bool, notify=changed)
    def canRedo(self):
        return not self.busy and self._history.can_redo

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(str, notify=pagesChanged)
    def title(self):
        if not self._documents:
            return 'PDF'
        return self._documents[0].name if len(self._documents) == 1 else '합친 PDF'

    @Property(int, notify=selectedChanged)
    def index(self):
        return self._index

    @Property(int, notify=pagesChanged)
    def count(self):
        return len(self._pages)

    @Property('QVariantList', notify=pagesChanged)
    def pages(self):
        return [{'name': self._documents[p.source].name, 'sourcePage': p.number + 1,
                 'thumb': f'image://pdf/thumb/{self._revision}/{i}'}
                for i, p in enumerate(self._pages)]

    @Property(str, notify=selectedChanged)
    def pageUrl(self):
        return f'image://pdf/page/{self._revision}/{self._index}' if self._index >= 0 else ''

    @Property(int, notify=searchChanged)
    def matchCount(self):
        return len(self._matches)

    @Property(int, notify=searchChanged)
    def matchPosition(self):
        return self._match_cursor + 1

    def _clear_search(self):
        self._matches = []
        self._match_cursor = -1
        self.searchChanged.emit()

    def _publish(self, documents, pages, index, *, record=True, reset=False):
        snapshot = (documents, pages, index)
        if reset:
            self._saved_layout = (documents, pages)
            self._history.reset(snapshot)
        elif record:
            # Update selection in the current history snapshot before recording.
            self._history.current = (self._documents, self._pages, self._index)
            self._history.push(snapshot)
        # Publishing is owner-thread only, with no search worker in flight.
        if documents is not self._documents:
            self._search_cache.prepare(documents)
        self._documents, self._pages, self._index = snapshot
        self._dirty = (documents, pages) != self._saved_layout
        self._revision += 1
        self.images.cache.publish(documents, pages, self._revision)
        self._clear_search()
        self.pagesChanged.emit()
        self.selectedChanged.emit()
        self.changed.emit()

    @Slot()
    def undo(self):
        if self.canUndo:
            self._history.current = (self._documents, self._pages, self._index)
            self._status = '페이지 편집을 실행 취소했습니다.'
            self._publish(*self._history.undo(), record=False)

    @Slot()
    def redo(self):
        if self.canRedo:
            self._history.current = (self._documents, self._pages, self._index)
            self._status = '페이지 편집을 다시 실행했습니다.'
            self._publish(*self._history.redo(), record=False)

    def _start(self, work, done, status):
        if self._closed or self.busy:
            return
        try:
            future = self._pool.submit(work)
        except (RuntimeError, OSError):
            # submit() queues the job before starting its first thread. Never
            # leave a rejected export to execute on a later request.
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-pdf')
            self._status = 'PDF 작업을 시작하지 못했습니다. 다시 시도하세요.'
            self.changed.emit()
            return
        self._future = future
        self._done = done
        self._status = status
        self._completion.watch(future)
        self.changed.emit()

    def _finish(self):
        if self._closed or self._future is None or not self._future.done():
            return
        future, done = self._future, self._done
        self._future = self._done = None
        try:
            done(future.result())
        except FileExistsError:
            self._status = '같은 이름의 파일이 있습니다. 다른 이름으로 저장하세요.'
        except NotesError as error:
            self._status = ('파일은 생성됐지만 저장 완료를 확인하지 못했습니다. 저장 위치를 확인하세요.'
                            if error.code == 'export-sync-failed' else
                            '파일을 읽지 못했습니다. 형식, 크기와 권한을 확인하세요.')
        except (ValueError, OSError, PdfiumError, OverflowError):
            self._status = 'PDF 작업을 완료하지 못했습니다. 파일 형식, 크기와 권한을 확인하세요.'
        self.changed.emit()

    @Slot(QUrl, bool)
    def openPdf(self, url, append):
        if self.busy:
            return
        try:
            path = _local_pdf_path(url)
        except ValueError:
            self._status = '로컬 PDF 파일의 절대 경로를 선택하세요.'
            self.changed.emit()
            return
        if path.suffix.lower() != '.pdf':
            self._status = 'PDF 파일을 선택하세요.'
            self.changed.emit()
            return
        docs = self._documents if append else ()
        pages = self._pages if append else ()

        def work():
            data = read_regular_file(path, MAX_BYTES, 'invalid-pdf', 'pdf-limit')
            return append_document(docs, pages, load_document(path.name, data))

        def done(result):
            new_docs, new_pages = result
            self._status = '문서를 추가했습니다.' if append and pages else 'PDF를 열었습니다.'
            self._publish(new_docs, new_pages, len(pages), reset=not (append and pages))

        self._start(work, done, 'PDF를 여는 중입니다.')

    @Slot(int)
    def select(self, index):
        if not self.busy and 0 <= index < len(self._pages):
            self._index = index
            cursor = bisect_left(self._matches, index)
            cursor = cursor if cursor < len(self._matches) and self._matches[cursor] == index else -1
            changed = cursor != self._match_cursor
            self._match_cursor = cursor
            self.selectedChanged.emit()
            if changed:
                self.searchChanged.emit()

    @Slot(int)
    def move(self, offset):
        target = self._index + offset
        if self.busy or offset not in (-1, 1) or not 0 <= target < len(self._pages) or self._index < 0:
            return
        self.moveTo(target)

    @Slot(int)
    def moveTo(self, target):
        if self.busy or self._index < 0 or not 0 <= target < len(self._pages) or target == self._index:
            return
        pages = list(self._pages)
        pages.insert(target, pages.pop(self._index))
        self._status = '페이지 순서를 변경했습니다.'
        self._publish(self._documents, tuple(pages), target)

    @Slot()
    def rotate(self):
        if self.busy or self._index < 0:
            return
        pages = list(self._pages)
        page = pages[self._index]
        pages[self._index] = replace(page, turns=(page.turns + 1) % 4)
        self._status = '페이지를 회전했습니다.'
        self._publish(self._documents, tuple(pages), self._index)

    @Slot()
    def removePage(self):
        if self.busy or self._index < 0 or len(self._pages) <= 1:
            return
        pages = self._pages[:self._index] + self._pages[self._index + 1:]
        self._status = '페이지를 구성에서 제외했습니다. 원본은 유지합니다.'
        self._publish(self._documents, pages, min(self._index, len(pages) - 1))

    @Slot(str)
    def search(self, query):
        if self.busy or not self._pages:
            return
        empty = not query.strip()
        if empty:
            self._search_cache.clear()
        self._clear_search()
        # searchChanged can synchronously start another worker. Its cache
        # belongs to that worker until completion on the owner thread.
        if self.busy:
            return
        if empty:
            self._status = '검색을 지웠습니다.'
            self.changed.emit()
            return
        docs, pages = self._documents, self._pages

        def done(result):
            self._matches = result
            # Search from the reading position, wrapping only at the end.
            self._match_cursor = bisect_left(result, self._index) % len(result) if result else -1
            self._status = f'검색 결과 {len(result)}페이지' if result else '검색 결과가 없습니다.'
            if result and result[self._match_cursor] != self._index:
                self.select(result[self._match_cursor])
            self.searchChanged.emit()

        self._start(lambda: search_pages(docs, pages, query, cache=self._search_cache), done, '문서를 검색하는 중입니다.')

    @Slot(int)
    def nextMatch(self, offset):
        if not self.busy and self._matches and offset in (-1, 1):
            # Navigation is relative to the page being read, not the last
            # search hit. Manual page jumps can leave the hit list entirely.
            cursor = (bisect_right(self._matches, self._index) if offset == 1
                      else bisect_left(self._matches, self._index) - 1)
            self.select(self._matches[cursor % len(self._matches)])

    @Slot(str, result=int)
    def rangePageCount(self, spec):
        """Validate a draft range without mutating status or the document."""
        if self.busy:
            return 0
        try:
            return len(page_indices(spec, len(self._pages)))
        except ValueError:
            return 0

    @Slot(str, result=bool)
    def validateRange(self, spec):
        if self.busy:
            return False
        if not self.rangePageCount(spec):
            self._status = '페이지 범위를 확인하세요 (예: 1-3, 마지막 또는 홀수). 중복 페이지는 허용하지 않습니다.'
            self.changed.emit()
            return False
        return True

    @Slot(QUrl, str)
    def saveRange(self, url, spec):
        if not self.validateRange(spec):
            return
        pages = tuple(self._pages[i] for i in page_indices(spec, len(self._pages)))
        self._save(url, pages, True)

    @Slot(QUrl, bool)
    def saveCopy(self, url, extract):
        if self._index < 0:
            return
        pages = (self._pages[self._index],) if extract else self._pages
        self._save(url, pages, extract)

    def _save(self, url, pages, extract):
        if self.busy or not pages:
            return
        try:
            path = _local_pdf_path(url)
        except ValueError:
            self._status = '로컬 PDF 저장 위치의 절대 경로를 선택하세요.'
            self.changed.emit()
            return
        if path.suffix.lower() != '.pdf':
            self._status = 'PDF 확장자로 저장하세요.'
            self.changed.emit()
            return
        docs = self._documents

        def work():
            with publish_new_file(path) as target:
                export_pdf_checked(docs, pages, target)

        def done(_):
            if not extract:
                self._saved_layout = (docs, pages)
                self._dirty = False
            self._status = '새 PDF를 저장했습니다: ' + path.name

        self._start(work, done, 'PDF를 저장하는 중입니다.')

    def wait_for_pdf(self):
        if self._closed:
            return
        self._closed = True
        self._completion.close()
        self._pool.shutdown(wait=True)
        self._future = self._done = None
        self._search_cache.clear()
        self.images.cache.publish((), (), self._revision + 1)
