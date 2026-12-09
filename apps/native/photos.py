"""Bounded, local-only photo decoding and non-destructive editing."""
import os
from math import isfinite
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
            # scandir supplies a basename, not a path. Do not construct a
            # Path just to reject unrelated files in a large folder.
            name = entry.name
            dot = name.rfind('.')
            if name.startswith('.') or dot <= 0 or name[dot:].lower() not in SUFFIXES:
                continue
            if entry.is_file(follow_symlinks=False):
                result.append(folder / name)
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


def crop_bounds(width, height, ratio):
    if isinstance(ratio, tuple):
        if len(ratio) != 4 or not all(isinstance(v, (int, float)) and isfinite(v) for v in ratio):
            raise ValueError("invalid-crop")
        x, y, w, h = ratio
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1.000000001 or y + h > 1.000000001:
            raise ValueError("invalid-crop")
        left, top = min(width - 1, round(x * width)), min(height - 1, round(y * height))
        right = min(width, max(left + 1, round((x + w) * width)))
        bottom = min(height, max(top + 1, round((y + h) * height)))
        return left, top, right - left, bottom - top
    if ratio not in RATIOS:
        raise ValueError("invalid-crop")
    target = RATIOS[ratio]
    if target is None:
        return 0, 0, width, height
    a, b = target
    if width * b > height * a:
        w, h = max(1, height * a // b), height
    else:
        w, h = width, max(1, width * b // a)
    return (width - w) // 2, (height - h) // 2, w, h


def compose_crop(width, height, ratio, x, y, w, h):
    """Convert a drag on the current cropped preview into original coordinates."""
    if not all(isfinite(v) for v in (x, y, w, h)):
        raise ValueError("invalid-crop")
    if min(x, y) < 0 or min(w, h) < .01 or x + w > 1.000000001 or y + h > 1.000000001:
        raise ValueError("invalid-crop")
    ox, oy, ow, oh = crop_bounds(width, height, ratio)
    return ((ox + x * ow) / width, (oy + y * oh) / height,
            w * ow / width, h * oh / height)


def rotate_crop(ratio, width, height):
    """Rotate the current pixel rectangle, rather than recropping the image."""
    if ratio == "original":
        return ratio
    x, y, w, h = crop_bounds(width, height, ratio)
    # A clockwise turn maps the old rectangle into the swapped image size.
    bounds = (height - y - h, x, h, w)
    # Keep a named ratio only when it represents exactly the same pixels.
    # Odd-sized center crops may otherwise shift by one pixel.
    if isinstance(ratio, str) and crop_bounds(height, width, ratio) == bounds:
        return ratio
    for preset in RATIOS:
        if preset != "original" and crop_bounds(height, width, preset) == bounds:
            return preset
    return bounds[0] / height, bounds[1] / width, h / height, w / width


def edit_geometry(source, turns, ratio, *, preview=None):
    """Rotate and crop once; the result remains an immutable brightness base."""
    if turns not in range(4):
        raise ValueError("invalid-edit")
    if source.isNull():
        raise ValueError("empty-photo")
    if preview is not None and preview.size() != source.size():
        # Resolve crop pixels on the full image, not on a downsampled grid.
        width, height = source.width(), source.height()
        rw, rh = (height, width) if turns % 2 else (width, height)
        x, y, w, h = crop_bounds(rw, rh, ratio)
        if (x, y, w, h) == (0, 0, rw, rh):
            return edit_geometry(preview, turns, "original")
        # Invert the quarter-turn so only the selected source rectangle is
        # copied and scaled. Never rotate the entire full-size image for UI.
        bounds = ((x, y, w, h), (y, height - x - w, h, w),
                  (width - x - w, height - y - h, w, h),
                  (width - y - h, x, h, w))[turns]
        image = source.copy(*bounds)
        limit = max(preview.width(), preview.height())
        if max(image.width(), image.height()) > limit:
            image = image.scaled(limit, limit, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        return edit_geometry(image, turns, "original")
    image = source.transformed(QTransform().rotate(turns * 90)) if turns else QImage(source)
    bounds = crop_bounds(image.width(), image.height(), ratio)
    if bounds != (0, 0, image.width(), image.height()):
        image = image.copy(*bounds)
    return image


def edit_brightness(source, brightness):
    if not -100 <= brightness <= 100 or source.isNull():
        raise ValueError("invalid-edit")
    image = QImage(source)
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


def edit_photo(source, turns, ratio, brightness):
    if not -100 <= brightness <= 100:
        raise ValueError("invalid-edit")
    return edit_brightness(edit_geometry(source, turns, ratio), brightness)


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
