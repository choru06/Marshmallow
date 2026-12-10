"""Qt bridge for a local library. Only the metadata worker reads imported media."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import uuid
from PySide6.QtCore import Property, Signal, Slot, QUrl
from .host import AppHost
from .future_delivery import FutureDelivery
from .music_core import MusicLibrary, data_path, inspect_batch, inspect_folder, MAX_BATCH, MAX_FOLDER_TRACKS, InspectionCache


class MusicHost(AppHost):
    musicChanged = Signal()
    musicStateChanged = Signal()

    def __init__(self, *args, music_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = None
        self._rows = []
        self._playlists = []
        self._status = ''
        self._refresh_required = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-music')
        self._future = None
        self._inspection_cache = InspectionCache()
        self._import_limit = MAX_BATCH
        self._art = tempfile.TemporaryDirectory(prefix='mallow-music-art-')
        self._art_path = None
        self._completion = FutureDelivery(self, self._finish)
        try:
            self._store = MusicLibrary(music_path if music_path is not None else data_path())
            self._rows, self._playlists = self._store.snapshot()
        except (OSError, ValueError, sqlite3.Error):
            self._status = '음악 라이브러리를 열 수 없습니다.'
            if self._store is not None:
                self._store.close()
                self._store = None

    @Property(bool, notify=musicStateChanged)
    def musicAvailable(self):
        return self._store is not None

    @Property(bool, notify=musicStateChanged)
    def musicBusy(self):
        return self._future is not None

    @Property(bool, notify=musicStateChanged)
    def musicRefreshRequired(self):
        return self._refresh_required

    @Property(str, notify=musicStateChanged)
    def musicStatus(self):
        return self._status

    @Property('QVariantList', notify=musicChanged)
    def musicRows(self):
        return self._rows

    @Property('QVariantList', notify=musicChanged)
    def musicPlaylists(self):
        return self._playlists

    def _message(self, message):
        self._status = message
        self.musicStateChanged.emit()

    def _refresh_snapshot(self, committed_message=''):
        if self._store is None or self.musicBusy:
            return False
        try:
            rows, playlists = self._store.snapshot()
        except (OSError, ValueError, sqlite3.Error):
            # A committed write and a failed readback are different outcomes.
            # Preserve the last complete observation; retry must only read.
            self._refresh_required = True
            prefix = committed_message + ' · ' if committed_message else ''
            self._message(prefix + '목록을 다시 읽지 못했습니다.')
            return False
        recovering = self._refresh_required
        self._rows, self._playlists = rows, playlists
        self._refresh_required = False
        # Publish the status before signals can synchronously start new work.
        if committed_message:
            self._status = committed_message
        elif recovering:
            self._status = '라이브러리를 다시 읽었습니다.'
        self.musicChanged.emit()
        if committed_message or recovering:
            self.musicStateChanged.emit()
        return True

    @Slot(result=bool)
    def refreshMusic(self):
        return self._refresh_snapshot()

    @Slot('QVariantList', result=bool)
    def importMusic(self, urls):
        if self._store is None or self.musicBusy or self._refresh_required:
            return False
        try:
            if not 0 < len(urls) <= MAX_BATCH:
                raise ValueError()
            paths = []
            for value in urls:
                url = QUrl(value)
                if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
                    raise ValueError()
                paths.append(url.toLocalFile())
        except (TypeError, ValueError):
            self._message('로컬 음악 파일을 한 번에 32개까지 선택하세요.')
            return False
        return self._start_import(inspect_batch, paths, MAX_BATCH, '음악 정보를 읽는 중…')

    @Slot(QUrl, result=bool)
    def importMusicFolder(self, url):
        if self._store is None or self.musicBusy or self._refresh_required or not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
            return False
        return self._start_import(inspect_folder, url.toLocalFile(), MAX_FOLDER_TRACKS,
                                  '폴더 음악 정보를 읽는 중…')

    def _start_import(self, inspect, target, limit, message):
        try:
            future = self._pool.submit(inspect, target, cache=self._inspection_cache)
        except (OSError, RuntimeError):
            # A failed thread start can leave a queued job. Retire its queue
            # before the next import, rather than inspecting rejected paths.
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-music')
            self._inspection_cache.clear()
            self._message('음악 가져오기를 시작하지 못했습니다. 다시 시도하세요.')
            return False
        self._import_limit = limit
        self._future = future
        # Establish the completion owner before publishing a synchronous signal.
        self._completion.watch(future)
        self._message(message)
        return True

    def _finish(self):
        if self._future is None or not self._future.done():
            return
        future, self._future = self._future, None
        try:
            rows, skipped = future.result()
            self._store.add(rows, self._import_limit)
        except ValueError as error:
            self._inspection_cache.clear()
            messages = {'folder-limit': '폴더는 최대 256곡, 5000개 항목까지 가져올 수 있습니다.',
                        'changed-file': '가져오는 동안 파일이 변경되었습니다. 다시 선택하세요.',
                        'changed-folder': '가져오는 동안 폴더가 변경되었습니다. 다시 선택하세요.'}
            self._message(messages.get(str(error), '라이브러리 한도 또는 파일 형식을 확인하세요.'))
        except Exception:
            self._inspection_cache.clear()
            # A parser failure or a failed transaction cannot silently appear successful.
            self._message('음악을 가져오지 못했습니다. 라이브러리 한도(1000곡)와 파일을 확인하세요.')
        else:
            self._refresh_snapshot(f'{len(rows)}개 추가 또는 갱신 · {skipped}개 건너뜀')

    @Slot(str, result='QVariantMap')
    def musicSource(self, track_id):
        if self._store is None:
            return {'ok': False, 'error': '라이브러리를 열 수 없습니다.'}
        try:
            path, art = self._store.source(track_id)
        except (OSError, ValueError, sqlite3.Error):
            return {'ok': False, 'error': '파일이 없거나 변경되었습니다. 다시 가져오세요.'}
        # Audio approval and optional artwork I/O have different failure domains.
        art_url = QUrl()
        old, self._art_path = self._art_path, None
        if isinstance(art, bytes) and 0 < len(art) <= 65536:
            target = Path(self._art.name) / (uuid.uuid4().hex + '.jpg')
            try:
                target.write_bytes(art)
            except OSError:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    pass  # The private temporary directory owns final cleanup.
            else:
                self._art_path = target
                art_url = QUrl.fromLocalFile(str(target))
        if old:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                pass  # Stale artwork must not prevent a valid audio dispatch.
        return {'ok': True, 'url': QUrl.fromLocalFile(path), 'art': art_url}

    @Slot(str, result=bool)
    def removeMusic(self, track_id):
        if self._store is None or self.musicBusy or self._refresh_required:
            return False
        try:
            self._store.remove(track_id)
        except (OSError, ValueError, sqlite3.Error):
            self._message('라이브러리에서 제거하지 못했습니다.')
            return False
        # A worker cannot be active here; discard cached private metadata.
        self._inspection_cache.clear()
        self._refresh_snapshot('라이브러리에서 제거했습니다. 원본 파일은 유지됩니다.')
        return True

    @Slot(str, 'QVariantList', result='QVariantMap')
    def saveMusicPlaylist(self, name, ids):
        if self._store is None or self.musicBusy:
            return {'ok': False, 'error': '라이브러리를 사용할 수 없습니다.'}
        if self._refresh_required:
            return {'ok': False, 'error': '목록을 다시 읽으세요.'}
        try:
            self._store.save_playlist(name, list(ids))
        except (OSError, ValueError, sqlite3.Error) as error:
            messages = {'duplicate-playlist': '같은 이름의 재생 목록이 있습니다.',
                        'playlist-limit': '재생 목록은 최대 100개입니다.'}
            return {'ok': False, 'error': messages.get(str(error), '이름과 대기열을 확인하세요.')}
        return {'ok': True, 'refreshed': self._refresh_snapshot('재생 목록을 저장했습니다.')}

    @Slot(str, str, 'QVariantList', str, 'QVariantList', bool, result='QVariantMap')
    def updateMusicPlaylist(self, playlist_id, expected_name, expected_ids, name, ids, replace):
        if self._store is None or self.musicBusy:
            return {'ok': False, 'error': '라이브러리를 사용할 수 없습니다.'}
        if self._refresh_required:
            return {'ok': False, 'error': '목록을 다시 읽으세요.'}
        try:
            self._store.update_playlist(playlist_id, expected_name, list(expected_ids), name, list(ids) if replace else None)
        except (OSError, ValueError, sqlite3.Error) as error:
            messages = {'conflict': '다른 창에서 목록이 변경되었습니다. 다시 선택하세요.',
                        'duplicate-playlist': '같은 이름의 재생 목록이 있습니다.'}
            self.refreshMusic()
            return {'ok': False, 'error': messages.get(str(error), '이름과 대기열을 확인하세요.')}
        return {'ok': True, 'refreshed': self._refresh_snapshot('재생 목록을 변경했습니다.')}

    @Slot(str, str, 'QVariantList', result='QVariantMap')
    def removeMusicPlaylist(self, playlist_id, expected_name, expected_ids):
        if self._store is None or self.musicBusy:
            return {'ok': False, 'error': '라이브러리를 사용할 수 없습니다.'}
        if self._refresh_required:
            return {'ok': False, 'error': '목록을 다시 읽으세요.'}
        try:
            self._store.remove_playlist(playlist_id, expected_name, list(expected_ids))
        except (OSError, ValueError, sqlite3.Error) as error:
            self.refreshMusic()
            return {'ok': False, 'error': '목록이 변경되었습니다. 다시 확인하세요.' if str(error) == 'conflict' else '재생 목록을 제거하지 못했습니다.'}
        return {'ok': True, 'refreshed': self._refresh_snapshot('재생 목록을 제거했습니다.')}

    def close_music(self):
        self._completion.close()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._inspection_cache.clear()
        self._future = None
        if self._store is not None:
            self._store.close()
            self._store = None
        self._art.cleanup()
