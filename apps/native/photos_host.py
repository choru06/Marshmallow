"""Local, non-destructive photo workspace; Qt image codecs, no new dependency."""
import math
import os
from pathlib import Path
import stat
import tempfile

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Property, QUrl, Signal, Slot, Qt
from PySide6.QtGui import QImage, QImageReader, QTransform
from PySide6.QtQuick import QQuickImageProvider

from .host import AppHost

EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
FORMATS = {b"png", b"jpeg", b"webp", b"bmp"}
MAX_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_ENTRIES = 5000
MAX_PHOTOS = 1000
PREVIEW_EDGE = 1400
THUMB_EDGE = 160
FULL_CROP = (0.0, 0.0, 1.0, 1.0)
DEFAULT_EDIT = (0, FULL_CROP, 0)


def scan_folder(folder):
    paths = []
    truncated = False
    with os.scandir(folder) as entries:
        for index, entry in enumerate(entries):
            if index >= MAX_ENTRIES:
                truncated = True
                break
            if Path(entry.name).suffix.lower() not in EXTENSIONS:
                continue
            try:
                if entry.is_file(follow_symlinks=False):
                    paths.append(Path(entry.path))
            except OSError:
                continue
    paths.sort(key=lambda path: (path.name.casefold(), path.name))
    return tuple(paths[:MAX_PHOTOS]), truncated or len(paths) > MAX_PHOTOS


def read_photo(path, edge=None):
    # Never follow the final symlink or block on a replaced FIFO/device.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_BYTES:
            raise ValueError("지원하지 않는 파일 또는 32 MiB 초과 이미지입니다.")
        data = stream.read(MAX_BYTES + 1)
        after = os.fstat(stream.fileno())
        if (len(data) != before.st_size or before.st_mtime_ns != after.st_mtime_ns
                or before.st_ctime_ns != after.st_ctime_ns or before.st_size != after.st_size):
            raise ValueError("읽는 동안 파일이 변경되었습니다.")
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    size = reader.size()
    if (bytes(reader.format()) not in FORMATS or not size.isValid()
            or size.width() * size.height() > MAX_PIXELS):
        raise ValueError("지원하지 않는 형식 또는 2,400만 픽셀 초과 이미지입니다.")
    if edge and max(size.width(), size.height()) > edge:
        size.scale(edge, edge, Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(size)
    image = reader.read()
    if image.isNull() or image.width() * image.height() > MAX_PIXELS:
        raise ValueError("이미지를 읽을 수 없습니다.")
    return scaled(image, edge) if edge else image


def scaled(image, edge):
    if max(image.width(), image.height()) <= edge:
        return image
    return image.scaled(edge, edge, Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def rotate_crop(crop):
    x, y, w, h = crop
    return (max(0., 1 - y - h), x, h, w)


def subcrop(crop, x, y, w, h):
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        raise ValueError("invalid crop")
    x, y = max(0., min(1., x)), max(0., min(1., y))
    w, h = min(1. - x, w), min(1. - y, h)
    if w < .01 or h < .01:
        raise ValueError("crop too small")
    ox, oy, ow, oh = crop
    return (ox + x * ow, oy + y * oh, w * ow, h * oh)


def render_photo(original, edit):
    turns, (x, y, w, h), brightness = edit
    image = original.transformed(QTransform().rotate(90 * turns)) if turns else QImage(original)
    iw, ih = image.width(), image.height()
    left = min(iw - 1, max(0, round(x * iw)))
    top = min(ih - 1, max(0, round(y * ih)))
    right = min(iw, max(left + 1, round((x + w) * iw)))
    bottom = min(ih, max(top + 1, round((y + h) * ih)))
    if (left, top, right, bottom) != (0, 0, iw, ih):
        image = image.copy(left, top, right - left, bottom - top)
    if brightness:
        rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
        pixels = bytearray(rgba.constBits())
        delta = round(255 * brightness / 100)
        lut = bytes(max(0, min(255, i + delta)) for i in range(256))
        for channel in range(3):
            pixels[channel::4] = pixels[channel::4].translate(lut)
        image = QImage(bytes(pixels), rgba.width(), rgba.height(), rgba.bytesPerLine(),
                       QImage.Format.Format_RGBA8888).copy()
        image.setColorSpace(rgba.colorSpace())
    return image


def export_copy(image, folder, stem):
    """Encode to a private temp file, then publish without replacing any path."""
    folder = Path(folder)
    fd, temporary = tempfile.mkstemp(prefix=".mallow-photo-", suffix=".png", dir=folder)
    os.close(fd)
    try:
        if not image.save(temporary, "PNG"):
            raise OSError("PNG 인코딩에 실패했습니다.")
        with open(temporary, "rb") as stream:
            os.fsync(stream.fileno())
        for number in range(1, 1001):
            suffix = "-edited" if number == 1 else f"-edited-{number}"
            # Reserve room for the suffix, including multibyte filenames.
            short = stem.encode("utf-8", "surrogateescape")[:180].decode("utf-8", "ignore")
            target = folder / (short + suffix + ".png")
            try:
                os.link(temporary, target)
            except FileExistsError:
                continue
            return target
        raise OSError("사용 가능한 복사본 이름을 찾지 못했습니다.")
    finally:
        os.unlink(temporary)


class PhotosProvider(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.thumbnails = (0, ())
        self.preview = (0, QImage(), QImage())

    def requestImage(self, image_id, size, requested_size):
        # Snapshot immutable references; thumbnail decoding can run on Qt's worker.
        try:
            kind, generation, *rest = image_id.split("/")
            generation = int(generation)
            if kind == "thumb":
                current, paths = self.thumbnails
                index = int(rest[0])
                image = read_photo(paths[index], THUMB_EDGE) if current == generation and 0 <= index < len(paths) else QImage()
            else:
                current, edited, original = self.preview
                image = QImage(original if kind == "original" else edited) if current == generation else QImage()
        except (OSError, ValueError, IndexError):
            image = QImage()
        if image.isNull():
            # A neutral empty thumbnail, rather than a QML load warning.
            image = QImage(1, 1, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
        if size is not None:
            size.setWidth(image.width())
            size.setHeight(image.height())
        return image


class PhotosHost(AppHost):
    photosChanged = Signal()
    photoRowsChanged = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider = PhotosProvider()
        self._paths = ()
        self._folder = ""
        self._index = -1
        self._generation = 0
        self._revision = 0
        self._source = QImage()
        self._small = QImage()
        self._edit = DEFAULT_EDIT
        self._edits = {}
        self._error = ""
        self._notice = ""

    @Property("QVariantMap", notify=photosChanged)
    def photos(self):
        valid = not self._source.isNull()
        turns, crop, brightness = self._edit
        return dict(folder=self._folder, count=len(self._paths), index=self._index,
                    name=self._paths[self._index].name if self._index >= 0 else "",
                    preview=f"image://photos/edited/{self._revision}" if valid else "",
                    original=f"image://photos/original/{self._revision}" if valid else "",
                    valid=valid, brightness=brightness, dirty=self._edit != DEFAULT_EDIT,
                    dimensions=f"{self._source.width()} × {self._source.height()}" if valid else "",
                    error=self._error, notice=self._notice,
                    folderUrl=QUrl.fromLocalFile(self._folder) if self._folder else QUrl())

    @Property("QVariantList", notify=photoRowsChanged)
    def photoRows(self):
        return [dict(name=p.name, thumb=f"image://photos/thumb/{self._generation}/{i}")
                for i, p in enumerate(self._paths)]

    def _publish(self):
        self._revision += 1
        edited = render_photo(self._small, self._edit) if not self._small.isNull() else QImage()
        self.provider.preview = (self._revision, edited, self._small)
        self.photosChanged.emit()

    @Slot(QUrl, result=bool)
    def openFolder(self, url):
        if not url.isLocalFile():
            return False
        try:
            folder = Path(url.toLocalFile()).resolve(strict=True)
            paths, truncated = scan_folder(folder)
        except (OSError, RuntimeError, ValueError):
            self._error = "폴더를 열 수 없습니다."
            self.photosChanged.emit()
            return False
        self._paths = paths
        self._folder = str(folder)
        self._generation += 1
        self.provider.thumbnails = (self._generation, paths)
        self.photoRowsChanged.emit()
        self._edits.clear()
        self._index = -1
        self._source = QImage()
        self._small = QImage()
        self._edit = DEFAULT_EDIT
        self._error = ""
        self._notice = "일부 항목만 표시합니다 (최대 5,000개 조사 / 사진 1,000장)." if truncated else ""
        if paths:
            self.selectPhoto(0)
        else:
            self._publish()
        return True

    @Slot(int)
    def selectPhoto(self, index):
        if not 0 <= index < len(self._paths) or (index == self._index and not self._source.isNull()):
            return
        self._index = index
        self._source = QImage()
        self._small = QImage()
        self._edit = DEFAULT_EDIT
        self._error = ""
        try:
            self._source = read_photo(self._paths[index])
            self._small = scaled(self._source, PREVIEW_EDGE)
            self._edit = self._edits.get(index, DEFAULT_EDIT)
        except (OSError, ValueError):
            self._error = "사진을 열 수 없습니다. 형식, 파일 크기 및 접근 권한을 확인하세요."
        self._publish()

    def _change(self, edit):
        if self._source.isNull():
            return
        self._edit = edit
        self._edits[self._index] = edit
        self._error = ""
        self._publish()

    @Slot(int)
    def setBrightness(self, value):
        turns, crop, _ = self._edit
        self._change((turns, crop, max(-100, min(100, value))))

    @Slot()
    def rotatePhoto(self):
        turns, crop, brightness = self._edit
        self._change(((turns + 1) % 4, rotate_crop(crop), brightness))

    @Slot(float, float, float, float)
    def cropPhoto(self, x, y, w, h):
        turns, crop, brightness = self._edit
        try:
            self._change((turns, subcrop(crop, x, y, w, h), brightness))
        except ValueError:
            self._error = "자르기 영역이 너무 작습니다."
            self.photosChanged.emit()

    @Slot()
    def resetPhoto(self):
        self._change(DEFAULT_EDIT)

    @Slot(QUrl, result=bool)
    def saveCopy(self, url):
        if self._source.isNull() or not url.isLocalFile():
            return False
        try:
            image = render_photo(self._source, self._edit)
            target = export_copy(image, url.toLocalFile(), self._paths[self._index].stem)
        except (OSError, ValueError):
            self._error = "복사본을 저장하지 못했습니다. 저장 위치와 권한을 확인하세요."
            self.photosChanged.emit()
            return False
        self._error = ""
        self._notice = "복사본 저장: " + str(target)
        self.photosChanged.emit()
        return True
