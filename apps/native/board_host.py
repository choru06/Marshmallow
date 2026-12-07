"""Qt bridge; imported image decoding runs on one bounded worker."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from .host import AppHost
from .board_core import BoardStore, data_path, inspect_batch, identity, MAX_BATCH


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
        self._future = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-board')
        self._temp = tempfile.TemporaryDirectory(prefix='mallow-board-preview-')
        self._poll = QTimer(self)
        self._poll.setInterval(50)
        self._poll.timeout.connect(self._finish)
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
                    'card-limit': '보드에는 최대 64개 카드를 저장할 수 있습니다.'}
        self._message(messages.get(str(error), '작업을 완료하지 못했습니다. 입력 및 저장소를 확인하세요.'))
        return False

    def _reload(self, board):
        boards = self._store.boards()
        if not any(row['id'] == board for row in boards):
            board = boards[0]['id'] if boards else ''
        rows = self._store.cards(board) if board else []
        paths = set()
        for row in rows:
            target = Path(self._temp.name) / (identity(row['id']) + '.jpg')
            raw = row.pop('preview')
            if not target.exists():
                target.write_bytes(raw)
            paths.add(target)
            row['source'] = QUrl.fromLocalFile(str(target))
        self._boards, self._board, self._cards = boards, board, rows
        self.boardChanged.emit()
        for path in Path(self._temp.name).glob('*.jpg'):
            if path not in paths:
                path.unlink(missing_ok=True)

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
        self._future = self._pool.submit(inspect_batch, paths)
        self._message('이미지 미리보기를 만드는 중…')
        self._poll.start()
        return True

    def _finish(self):
        if self._future is None or not self._future.done():
            return
        self._poll.stop()
        future, self._future = self._future, None
        try:
            rows, skipped = future.result()
            self._store.add(self._board, rows)
            self._reload(self._board)
            self._message(f'{len(rows)}개 추가 · {skipped}개 건너뜀')
        except Exception as error:
            self._error(error)

    @staticmethod
    def _revision(value):
        return int(value) if type(value) is float and value.is_integer() and 0 < value < 2**53-1 else value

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
        self._poll.stop()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
        if self._store is not None:
            self._store.close()
            self._store = None
        self._temp.cleanup()
