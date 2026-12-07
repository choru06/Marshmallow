"""Bounded, local-only photo decoding and non-destructive editing."""
import os
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QTransform
from .notes_files import read_regular_file, publish_new_file

SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
FORMATS = {b"png", b"jpeg", b"webp", b"bmp"}
MAX_BYTES = 48 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_ENTRIES = 5000
MAX_PHOTOS = 500
RATIOS = {"original": None, "square": (1, 1), "4:3": (4, 3), "16:9": (16, 9)}


def list_photos(folder):
    folder = Path(folder)
    result = []
    with os.scandir(folder) as entries:
        for index, entry in enumerate(entries):
            if index >= MAX_ENTRIES:
                raise ValueError("folder-limit")
            if entry.name.startswith(".") or Path(entry.name).suffix.lower() not in SUFFIXES:
                continue
            if entry.is_file(follow_symlinks=False):
                result.append(folder / entry.name)
                if len(result) > MAX_PHOTOS:
                    raise ValueError("photo-limit")
    return sorted(result, key=lambda path: (path.name.casefold(), path.name))


def read_photo(path, limit=None):
    # Reuse the established regular-file and observed-change boundary.
    if Path(path).suffix.lower() not in SUFFIXES:
        raise ValueError("unsupported-photo")
    raw = read_regular_file(path, MAX_BYTES, "invalid-photo", "photo-limit")
    buffer = QBuffer()
    buffer.setData(QByteArray(raw))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    size = reader.size()
    if (bytes(reader.format()) not in FORMATS or not size.isValid()
            or size.width() * size.height() > MAX_PIXELS):
        raise ValueError("unsupported-photo")
    if limit and max(size.width(), size.height()) > limit:
        reader.setScaledSize(size.scaled(limit, limit, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError("decode-failed")
    return image


def edit_photo(source, turns, ratio, brightness):
    if ratio not in RATIOS or turns not in range(4) or not -100 <= brightness <= 100:
        raise ValueError("invalid-edit")
    if source.isNull():
        raise ValueError("empty-photo")
    image = source.transformed(QTransform().rotate(turns * 90)) if turns else QImage(source)
    target = RATIOS[ratio]
    if target:
        width, height = image.width(), image.height()
        a, b = target
        if width * b > height * a:
            crop_w, crop_h = max(1, height * a // b), height
        else:
            crop_w, crop_h = width, max(1, width * b // a)
        image = image.copy((width - crop_w) // 2, (height - crop_h) // 2, crop_w, crop_h)
    if brightness:
        # SourceAtop keeps destination alpha, unlike an ordinary overlay.
        # This is a simple display-referred brightness blend, not RAW exposure.
        image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(image)
        try:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
            channel = 255 if brightness > 0 else 0
            painter.fillRect(image.rect(), QColor(channel, channel, channel, round(abs(brightness) * 255 / 100)))
        finally:
            painter.end()
    return image


def save_copy(image, path):
    path = Path(path)
    if path.suffix.lower() != ".png" or image.isNull():
        raise ValueError("png-only")
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError("encode-failed")
    # Same no-replacement publication contract as native document exports.
    with publish_new_file(path) as target:
        target.write(bytes(buffer.data()))
