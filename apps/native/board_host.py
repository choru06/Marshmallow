"""Qt bridge; imported image decoding runs on one bounded worker."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import sqlite3
import tempfile
from PySide6.QtCore import Property, Signal, Slot, QUrl
from .host import AppHost
from .future_delivery import FutureDelivery
from .board_core import BoardStore, data_path, inspect_batch, MAX_BATCH


class BoardHost(AppHost):
    boardChanged = Signal()
    boardStateChanged = Signal()

    def __init__(self, *args, board_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        self._boards = []
        self._cards = []
        self._board = ''
        self._status = ''
        self._layout_undo = None
        self._layout_redo = None
        self._future = None
        self._finishing = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-board')
        self._preview_paths = {}
        self._preview_version = None
        self._temp = tempfile.TemporaryDirectory(prefix='mallow-board-preview-')
        self._completion = FutureDelivery(self, self._finish)
        try:
            self._store = BoardStore(board_path if board_path is not None else data_path())
            self._boards = self._store.boards()
        except (OSError, ValueError, sqlite3.Error):
            if self._store is not None:
                self._store.close()
                self._store = None
            self._status = '보드 저장소를 열 수 없습니다.'

    @Property(bool, notify=boardStateChanged)
    def boardAvailable(self):
        return self._store is not None

    @Property(bool, notify=boardStateChanged)
    def boardBusy(self):
        return self._future is not None

    @Property(bool, notify=boardStateChanged)
    def canUndoLayout(self):
        return self._layout_undo is not None and self._layout_undo[0] == self._board and not self.boardBusy

    @Property(bool, notify=boardStateChanged)
    def canRedoLayout(self):
        return self._layout_redo is not None and self._layout_redo[0] == self._board and not self.boardBusy

    @Property(str, notify=boardStateChanged)
    def boardStatus(self):
        return self._status

    @Property(str, notify=boardChanged)
    def activeBoard(self):
        return self._board

    @Property('QVariantList', notify=boardChanged)
    def boardList(self):
        return self._boards

    @Property('QVariantList', notify=boardChanged)
    def boardCards(self):
        return self._cards

    def _message(self, value):
        self._status = value
        self.boardStateChanged.emit()

    def _error(self, error):
        messages = {'conflict': '다른 창에서 카드가 변경되었습니다. 새로고침하세요.',
                    'board-name-or-limit': '같은 이름이 있거나 보드 한도(32개)에 도달했습니다.',
                    'board-not-empty': '카드를 모두 제거한 빈 보드만 삭제할 수 있습니다.',
                    'card-limit': '보드에는 최대 64개 카드를 저장할 수 있습니다.',
                    'layout-too-large': '현재 카드 크기로는 캔버스에 배치할 수 없습니다. 크기를 줄이거나 일부만 선택하세요.',
                    'layout-empty': '배치할 카드를 선택하세요.',
                    'layout-needs-three': '균등 간격 배치는 카드 3개 이상이 필요합니다.',
                    'layout-insufficient-span': '현재 배치 범위가 좁습니다. 카드를 더 넓게 펼치거나 일부만 선택하세요.',
                    'board-space': '새 카드를 놓을 여유 공간이 없습니다. 기존 카드의 크기를 줄이거나 위치를 옮긴 후 다시 가져오세요.'}
        self._message(messages.get(str(error), '작업을 완료하지 못했습니다. 입력 및 저장소를 확인하세요.'))
        return False

    def _reload(self, board):
        boards = self._store.boards()
        if not any(row['id'] == board for row in boards):
            board = boards[0]['id'] if boards else ''
        cached = {card: path for card, path in self._preview_paths.items() if path.is_file()}
        if board:
            rows, payloads, version = self._store.card_snapshot(board, cached, self._preview_version)
        else:
            rows, payloads, version = [], {}, None
        paths = {}
        for row in rows:
            card = row['id']
            target = self._write_preview(card, payloads[card]) if card in payloads else cached[card]
            paths[card] = target
            row['source'] = QUrl.fromLocalFile(str(target))
        if board != self._board:
            self._layout_undo = self._layout_redo = None
        self._boards, self._board, self._cards = boards, board, rows
        self._preview_paths, self._preview_version = paths, version
        self.boardChanged.emit()
        # A boardChanged observer may have synchronously selected or loaded
        # another board. Only the newest published snapshot owns previews.
        current = set(self._preview_paths.values())
        for path in Path(self._temp.name).glob('*.jpg'):
            if path not in current:
                path.unlink(missing_ok=True)

    def _write_preview(self, card, raw):
        # A different payload for a reused ID must change its URL, not leave
        # QML's image cache displaying the previous bytes.
        target = Path(self._temp.name) / (card + '-' + hashlib.sha256(raw).hexdigest() + '.jpg')
        if not target.exists():
            stage = None
            try:
                with tempfile.NamedTemporaryFile(dir=self._temp.name, prefix='.preview-', delete=False) as stream:
                    stage = Path(stream.name)
                    stream.write(raw)
                stage.replace(target)
            finally:
                if stage is not None:
                    stage.unlink(missing_ok=True)
        return target

    @Slot()
    def refreshBoard(self):
        if self._store is None or self.boardBusy:
            return
        try:
            self._reload(self._board)
            self._message('')
        except (OSError, ValueError, sqlite3.Error) as error:
            self._error(error)

    @Slot(str, result=bool)
    def selectBoard(self, board):
        if self._store is None or self.boardBusy:
            return False
        try:
            if board not in {row['id'] for row in self._store.boards()}:
                raise ValueError('missing-board')
            self._reload(board)
            self._message('')
            return True
        except (OSError, ValueError, sqlite3.Error) as error:
            return self._error(error)

    @Slot(str, result=bool)
    def createBoard(self, name):
        if self._store is None or self.boardBusy:
            return False
        try:
            board = self._store.create(name)
            self._reload(board)
            self._message('')
            return True
        except (OSError, ValueError, sqlite3.Error) as error:
            return self._error(error)

    @Slot(str, 'QVariantList', result=bool)
    def importBoardImages(self, board, urls):
        if self._store is None or self.boardBusy or board != self._board or not board:
            return False
        try:
            if not 0 < len(urls) <= MAX_BATCH:
                raise ValueError('batch-limit')
            paths = []
            for value in urls:
                url = QUrl(value)
                if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
                    raise ValueError('invalid-file')
                paths.append(url.toLocalFile())
        except (ValueError, TypeError) as error:
            return self._error(error)
        try:
            future = self._pool.submit(inspect_batch, paths)
        except (RuntimeError, OSError):
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-board')
            self._message('이미지 가져오기를 시작하지 못했습니다. 다시 시도하세요.')
            return False
        self._future = future
        self._completion.watch(future)
        self._message('이미지 미리보기를 만드는 중…')
        return True

    def _finish(self):
        if self._store is None or self._finishing or self._future is None or not self._future.done():
            return
        self._finishing = True
        error = None
        try:
            rows, skipped = self._future.result()
            self._store.add(self._board, rows)
            self._reload(self._board)
        except Exception as exc:
            error = exc
        finally:
            self._future = None
            self._finishing = False
        # Completion owns the board and its previews until the commit and
        # publication finish. Only the final notification can start new work.
        if self._store is None:
            return
        if error is not None:
            self._error(error)
        else:
            self._message(f'{len(rows)}개 추가 · {skipped}개 건너뜀')

    @staticmethod
    def _revision(value):
        return int(value) if type(value) is float and value.is_integer() and 0 < value <= 2**53-1 else value

    @Slot(str, str, str, result=bool)
    def renameBoard(self, board, previous, name):
        if self._store is None or self.boardBusy or board != self._board:
            return False
        try:
            self._store.rename(board, previous, name)
            self._reload(board)
            self._message('보드 이름을 변경했습니다.')
            return True
        except (OSError, ValueError, sqlite3.Error) as error:
            return self._error(error)

    @Slot(str, 'QVariantList', str, int, int, result=bool)
    def arrangeBoard(self, board, snapshots, mode, dx, dy):
        if self._store is None or self.boardBusy or board != self._board:
            return False
        try:
            expected = [(row['id'], self._revision(row['revision'])) for row in snapshots]
            undo = self._store.arrange(board, expected, mode, dx, dy)
            if undo:
                self._layout_undo = (board, undo)
                self._layout_redo = None
                self._reload(board)
            self._message(f'{len(undo)}개 카드 위치를 변경했습니다.' if undo else '변경할 위치가 없습니다.')
            return True
        except (OSError, ValueError, sqlite3.Error, TypeError, KeyError) as error:
            return self._error(error)

    def _restore_layout(self, undo):
        attribute = '_layout_undo' if undo else '_layout_redo'
        opposite = '_layout_redo' if undo else '_layout_undo'
        snapshot = getattr(self, attribute)
        if self._store is None or self.boardBusy or snapshot is None or snapshot[0] != self._board:
            return False
        try:
            replacement = self._store.restore_layout(*snapshot)
            setattr(self, attribute, None)
            setattr(self, opposite, (self._board, replacement) if replacement else None)
            self._reload(self._board)
            self._message('배치를 실행 취소했습니다.' if undo else '배치를 다시 실행했습니다.')
            return True
        except (OSError, ValueError, sqlite3.Error) as error:
            # Do not overwrite more recent edits from this or another window.
            self._layout_undo = self._layout_redo = None
            return self._error(error)

    @Slot()
    def undoLayout(self):
        self._restore_layout(True)

    @Slot()
    def redoLayout(self):
        self._restore_layout(False)

    @Slot(str, 'QVariant', int, int, int, str, result=bool)
    def editBoardCard(self, card, revision, x, y, size, group):
        if self._store is None or self.boardBusy:
            return False
        try:
            self._store.edit(self._board, card, self._revision(revision), x, y, size, group)
            self._reload(self._board)
            self._message('')
            return True
        except (OSError, ValueError, sqlite3.Error) as error:
            return self._error(error)

    @Slot(str, 'QVariant', result=bool)
    def removeBoardCard(self, card, revision):
        if self._store is None or self.boardBusy:
            return False
        try:
            self._store.remove(self._board, card, self._revision(revision))
            self._reload(self._board)
            self._message('카드를 제거했습니다. 원본 파일은 변경하지 않았습니다.')
            return True
        except (OSError, ValueError, sqlite3.Error) as error:
            return self._error(error)

    @Slot(str, result=bool)
    def removeEmptyBoard(self, board):
        if self._store is None or self.boardBusy or self._board != board:
            return False
        try:
            self._store.remove_board(board)
            self._reload('')
            self._message('빈 보드를 삭제했습니다.')
            return True
        except (OSError, ValueError, sqlite3.Error) as error:
            return self._error(error)

    def close_board(self):
        self._completion.close()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
        if self._store is not None:
            self._store.close()
            self._store = None
        self._temp.cleanup()
