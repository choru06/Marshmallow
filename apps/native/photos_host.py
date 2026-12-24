"""Photo application state and bounded background I/O."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from PySide6.QtCore import Property, Signal, Slot, QUrl, QSize, Qt
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider

from .host import AppHost
from .future_delivery import FutureDelivery
from .photo_history import EditHistory
from .notes_store import NotesError
from .photos import (RATIOS, SUFFIXES, compose_crop, edit_brightness, edit_geometry,
                     edit_photo, list_photos, read_photo, rotate_crop, save_copy)


class PhotoImages(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.lock = Lock()
        self.paths = {}
        self.original = QImage()
        self.edited = QImage()
        self.original_revision = 0
        self.edited_revision = 0

    def requestImage(self, image_id, size, requested_size):
        key = image_id.split("/")
        with self.lock:
            path = self.paths.get(image_id)
            image = QImage()
            if key == ["before", str(self.original_revision)]:
                image = QImage(self.original)
            elif key == ["after", str(self.edited_revision)]:
                image = QImage(self.edited)
        if path is not None:
            try:
                image = read_photo(path, 160)
            except (OSError, ValueError, NotesError):
                pass
        if image.isNull():
            # An obsolete revision or corrupt entry never shows a different photo.
            image = QImage(1, 1, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        if requested_size.isValid() and not image.isNull():
            return image.scaled(requested_size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return image


class PhotosHost(AppHost):
    changed = Signal()
    photosChanged = Signal()
    selectionChanged = Signal()
    previewChanged = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.images = PhotoImages()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-photos")
        self._completion = FutureDelivery(self, self._finish)
        self._future = None
        self._callback = None
        self._closed = False
        self._retry_open = None
        self._photos = []
        self._thumb_overrides = {}
        self._folder = ""
        self._index = -1
        self._full = QImage()
        self._preview = QImage()
        self._geometry_key = None
        self._geometry_preview = QImage()
        self._turns = 0
        self._ratio = "original"
        self._brightness = 0
        self._saved = (0, "original", 0)
        self._history = EditHistory(self._saved)
        self._brightness_drag = False
        self._revision = 0
        self._selection_revision = 0
        self._generation = 0
        self._status = "폴더를 열어 사진을 둘러보세요."

    @Property(bool, notify=changed)
    def busy(self):
        return self._future is not None

    @Property(bool, notify=changed)
    def ready(self):
        return not self._full.isNull()

    @Property(bool, notify=changed)
    def dirty(self):
        return self.ready and self._edit() != self._saved

    @Property("QVariantList", notify=photosChanged)
    def photos(self):
        return [{"name": p.name, "thumb": "image://photos/" + self._thumb_overrides.get(i, f"thumb/{self._generation}/{i}")}
                for i, p in enumerate(self._photos)]

    @Property(int, notify=selectionChanged)
    def index(self):
        return self._index

    @Property(str, notify=changed)
    def folder(self):
        return self._folder

    @Property(str, notify=changed)
    def filename(self):
        if self._index >= 0:
            return self._photos[self._index].name
        if self.canRetry and self._retry_open[0] == "file":
            return self._retry_open[1].name
        return ""

    @Property(str, notify=changed)
    def dimensions(self):
        return f"{self._full.width()} × {self._full.height()}" if self.ready else ""

    @Property(str, notify=previewChanged)
    def previewUrl(self):
        return f"image://photos/after/{self._revision}" if self.ready else ""

    @Property(str, notify=selectionChanged)
    def originalUrl(self):
        return f"image://photos/before/{self._selection_revision}" if self.ready else ""

    @Property(str, notify=changed)
    def ratio(self):
        return 'custom' if isinstance(self._ratio, tuple) else self._ratio

    @Property(int, notify=changed)
    def brightness(self):
        return self._brightness

    @Property(bool, notify=changed)
    def canUndo(self):
        return self.ready and not self.busy and not self._brightness_drag and self._history.can_undo

    @Property(bool, notify=changed)
    def canRedo(self):
        return self.ready and not self.busy and not self._brightness_drag and self._history.can_redo

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(bool, notify=changed)
    def canRetry(self):
        return not self._closed and not self.busy and not self.ready and self._retry_open is not None

    @Slot()
    def retryOpen(self):
        if not self.canRetry:
            return
        kind, target = self._retry_open
        if kind == "selection":
            self.select(target)  # Refresh only the selected thumbnail.
        elif kind == "folder":
            self.openFolder(QUrl.fromLocalFile(str(target)))
        elif kind == "file":
            self.openFile(QUrl.fromLocalFile(str(target)))

    def _edit(self):
        return self._turns, self._ratio, self._brightness

    def _apply_edit(self, recipe, *, record=True):
        self.endBrightness()
        if record and not self._history.push(recipe):
            return
        self._turns, self._ratio, self._brightness = recipe
        self._refresh()

    @Slot()
    def undo(self):
        if self.canUndo:
            self._apply_edit(self._history.undo(), record=False)

    @Slot()
    def redo(self):
        if self.canRedo:
            self._apply_edit(self._history.redo(), record=False)

    def _start(self, work, done, message):
        if self._closed or self.busy:
            return
        # A new operation consumes the old intent before any notifications.
        # Only its own failed read may offer another explicit attempt.
        self._retry_open = None
        try:
            future = self._pool.submit(work)
        except (RuntimeError, OSError):
            # submit() can enqueue before thread creation fails. Retire that
            # executor so a rejected save cannot run on a subsequent start.
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-photos")
            self._status = "사진 작업을 시작하지 못했습니다. 다시 시도하세요."
            self.changed.emit()
            return
        self._future = future
        self._callback = done
        self._status = message
        self._completion.watch(future)
        self.changed.emit()

    def _finish(self):
        future = self._future
        if self._closed or future is None or not future.done() or self._callback is None:
            return
        callback = self._callback
        # Keep busy through every result publication; observers of preview,
        # selection and collection changes must not start another operation
        # before the old callback has finished committing its state.
        self._callback = None
        try:
            callback(future.result())
        except NotesError as error:
            self._status = ("파일은 생성됐지만 저장 완료를 확인하지 못했습니다. 저장 위치를 확인하세요."
                            if str(error) == "export-sync-failed" else
                            "파일을 읽거나 저장하지 못했습니다. 형식과 저장 위치를 확인하세요.")
        except FileExistsError:
            self._status = "같은 이름의 파일이 있습니다. 다른 이름을 선택하세요."
        except (ValueError, OSError):
            self._status = "사진을 열거나 저장하지 못했습니다. 파일 형식, 크기 및 권한을 확인하세요."
        finally:
            self._future = None
            if not self._closed:
                self.changed.emit()

    def _refresh(self):
        key = (self._turns, self._ratio)
        if key != self._geometry_key:
            self._geometry_preview = edit_geometry(self._full, *key, preview=self._preview)
            self._geometry_key = key
        edited = edit_brightness(self._geometry_preview, self._brightness)
        self._revision += 1
        with self.images.lock:
            self.images.edited = edited
            self.images.edited_revision = self._revision
        self.previewChanged.emit()
        self.changed.emit()

    def _set_photo(self, index, image, error=""):
        self._index = index
        self._full = image
        self._geometry_key = None
        self._geometry_preview = QImage()
        self._selection_revision += 1
        self._turns, self._ratio, self._brightness = 0, "original", 0
        self._saved = self._edit()
        self._history.reset(self._saved)
        self._brightness_drag = False
        if image.isNull():
            self._preview = QImage()
            with self.images.lock:
                self.images.original = self.images.edited = QImage()
                self.images.original_revision = self._selection_revision
            if index >= 0:
                self._retry_open = ("selection", index)
            self._status = error or "이 사진을 열 수 없습니다. 파일을 확인하세요."
        else:
            self._preview = image.scaled(QSize(1600, 1600), Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation) if max(image.width(), image.height()) > 1600 else QImage(image)
            with self.images.lock:
                self.images.original = QImage(self._preview)
                self.images.original_revision = self._selection_revision
            self._status = "원본은 변경하지 않습니다."
            self._refresh()
        if image.isNull():
            self.previewChanged.emit()
        self.selectionChanged.emit()

    def _replace_collection(self, folder, paths, index, image, *, error="", retry=None):
        if error and self.ready:
            # An unusable replacement must not evict the current preview,
            # its neighbours or undo/redo history.
            self._status = "현재 사진을 유지합니다. " + error
            return
        self._retry_open = retry
        self._photos = paths
        self._thumb_overrides.clear()
        self._folder = str(folder)
        self._generation += 1
        with self.images.lock:
            self.images.paths = {f"thumb/{self._generation}/{i}": p for i, p in enumerate(paths)}
        self._set_photo(index, image, error)
        self.photosChanged.emit()

    @Slot(QUrl)
    def openFolder(self, url):
        if self.busy or self.dirty or not url.isLocalFile():
            return
        folder = Path(url.toLocalFile()).absolute()

        def work():
            try:
                paths = list_photos(folder)
            except (OSError, ValueError):
                return None
            # Keep corrupt entries browsable; select the first decodable photo.
            for index, path in enumerate(paths):
                try:
                    return paths, index, read_photo(path)
                except (OSError, ValueError, NotesError):
                    continue
            return paths, -1, QImage()

        def done(result):
            if result is None:
                self._replace_collection(folder, [], -1, QImage(), error="폴더를 열 수 없습니다. 권한과 파일 수를 확인하세요.",
                                         retry=("folder", folder))
                return
            paths, index, image = result
            if index >= 0:
                self._replace_collection(folder, paths, index, image)
            elif paths:
                self._replace_collection(folder, paths, index, image, error="이 폴더의 사진을 열 수 없습니다.",
                                         retry=("folder", folder))
            else:
                self._replace_collection(folder, paths, index, image, error="지원하는 사진이 없습니다. 다른 폴더를 열어 보세요.")

        self._start(work, done, "사진을 찾는 중입니다.")

    @Slot(QUrl)
    def openFile(self, url):
        if self.busy or self.dirty or not url.isLocalFile():
            return
        path = Path(url.toLocalFile()).absolute()

        def work():
            try:
                image = read_photo(path)
            except (OSError, ValueError):
                return None
            try:
                paths = list_photos(path.parent)
            except (ValueError, OSError):
                paths = [path]
            if path not in paths:
                paths = [path]
            return paths, paths.index(path), image

        def done(result):
            if result is None:
                supported = path.suffix.lower() in SUFFIXES
                self._replace_collection(path.parent, [], -1, QImage(),
                                         error="사진을 열 수 없습니다. 파일을 확인하세요." if supported
                                         else "지원하지 않는 사진 형식입니다.",
                                         retry=("file", path) if supported else None)
                return
            paths, index, image = result
            self._replace_collection(path.parent, paths, index, image)

        self._start(work, done, "사진을 여는 중입니다.")

    @Slot(int)
    def select(self, index):
        if self.busy or self.dirty or not 0 <= index < len(self._photos) or (index == self._index and self.ready):
            return
        path = self._photos[index]
        retry = index == self._index
        def work():
            try:
                return read_photo(path)
            except (OSError, ValueError, NotesError):
                # Select the failed entry so previous/next can move past it.
                return QImage()

        def done(image):
            # A failed thumbnail may have been cached by Qt. On recovery,
            # retire only this URL; other photos retain their cached images.
            if retry and not image.isNull():
                old = self._thumb_overrides.get(index, f"thumb/{self._generation}/{index}")
                fresh = f"thumb/{self._generation}/{index}/retry/{self._selection_revision + 1}"
                with self.images.lock:
                    self.images.paths.pop(old, None)
                    self.images.paths[fresh] = path
                self._thumb_overrides[index] = fresh
            self._set_photo(index, image)
            if retry and not image.isNull():
                self.photosChanged.emit()

        self._start(work, done, "사진을 여는 중입니다.")

    @Slot()
    def discardEdits(self):
        """Restore the last exported edit (or the original), not an unrelated image."""
        if self.ready and not self.busy and self.dirty:
            self._brightness_drag = False
            self._history.reset(self._saved)
            self._status = "미저장 편집을 취소했습니다."
            self._apply_edit(self._saved, record=False)

    @Slot()
    def rotate(self):
        if self.ready and not self.busy:
            width, height = self._full.width(), self._full.height()
            if self._turns % 2:
                width, height = height, width
            self._apply_edit(((self._turns + 1) % 4,
                              rotate_crop(self._ratio, width, height), self._brightness))

    @Slot(str)
    def setRatio(self, ratio):
        if self.ready and not self.busy and ratio in RATIOS and ratio != self._ratio:
            self._apply_edit((self._turns, ratio, self._brightness))

    @Slot(float, float, float, float)
    def crop(self, x, y, w, h):
        if not self.ready or self.busy:
            return
        width, height = self._full.width(), self._full.height()
        if self._turns % 2:
            width, height = height, width
        try:
            ratio = compose_crop(width, height, self._ratio, x, y, w, h)
        except ValueError:
            self._status = "자를 영역을 충분히 크게 선택하세요."
            self.changed.emit()
            return
        self._apply_edit((self._turns, ratio, self._brightness))

    @Slot()
    def beginBrightness(self):
        if self.ready and not self.busy and not self._brightness_drag:
            self._brightness_drag = True
            self.changed.emit()

    @Slot(int)
    def previewBrightness(self, value):
        if self._brightness_drag and self.ready and not self.busy and -100 <= value <= 100 and value != self._brightness:
            self._brightness = value
            self._refresh()

    @Slot()
    def endBrightness(self):
        if self._brightness_drag:
            self._brightness_drag = False
            self._history.push(self._edit())
            self.changed.emit()

    @Slot(int)
    def setBrightness(self, value):
        if self.ready and not self.busy and -100 <= value <= 100 and value != self._brightness:
            self._apply_edit((self._turns, self._ratio, value))

    @Slot()
    def reset(self):
        if self.ready and not self.busy:
            self._status = "원본 보기로 돌아왔습니다."
            self._apply_edit((0, "original", 0))
            self.changed.emit()

    @Slot(QUrl)
    def saveCopy(self, url):
        if self.busy or not self.ready or not url.isLocalFile():
            return
        self.endBrightness()
        path = Path(url.toLocalFile())
        original = QImage(self._full)
        edit = self._edit()

        def work():
            save_copy(edit_photo(original, *edit), path)

        def done(_):
            self._saved = edit
            self._status = "복사본을 저장했습니다: " + path.name

        self._start(work, done, "복사본을 저장하는 중입니다.")

    def wait_for_photos(self):
        if self._closed:
            return
        self._closed = True
        self._retry_open = None
        self._completion.close()
        self._pool.shutdown(wait=True)
        self._future = self._callback = None
