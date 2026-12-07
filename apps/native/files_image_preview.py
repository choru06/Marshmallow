"""Decode only bounded PNG/JPEG input on the file browser's worker."""
import base64

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from .files_preview import read_preview, channel_png, image_preview_info

MAX_PIXELS = 16_000_000
MAX_EDGE = 1024


def load_preview(path, expected):
    result = read_preview(path, expected)
    if result['kind'] == 'text':
        return result
    raw = QByteArray(result['data'])
    buffer = QBuffer(raw)
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError('image buffer')
    reader = QImageReader(buffer, QByteArray(result['format'].encode('ascii')))
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.width() < 1 or size.height() < 1 or size.width() * size.height() > MAX_PIXELS:
        raise ValueError('image dimensions')
    if max(size.width(), size.height()) > MAX_EDGE:
        scaled = size.scaled(QSize(MAX_EDGE, MAX_EDGE), Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(QSize(max(1, scaled.width()), max(1, scaled.height())))
    picture = reader.read()
    if picture.isNull() or max(picture.width(), picture.height()) > MAX_EDGE:
        raise ValueError('image decode')
    encoded = QByteArray()
    output = QBuffer(encoded)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly) or not picture.save(output, 'PNG'):
        raise ValueError('image encoding')
    info = image_preview_info(size.width(), size.height(), picture.width(), picture.height(),
                              len(result['data']), result['format'], picture.hasAlphaChannel())
    return {'kind': 'image', 'width': size.width(), 'height': size.height(),
            'imageInfo': info,
            'source': 'data:image/png;base64,' + bytes(encoded.toBase64()).decode('ascii')}


def load_preview_channel(source, mode):
    """Decode only the already bounded, internally generated preview in memory."""
    prefix = 'data:image/png;base64,'
    if not source.startswith(prefix) or len(source) > 8 * 1024 * 1024:
        raise ValueError('invalid preview source')
    raw = base64.b64decode(source[len(prefix):], validate=True)
    picture = QImage.fromData(raw, 'PNG')
    if picture.isNull() or not (1 <= picture.width() <= MAX_EDGE and 1 <= picture.height() <= MAX_EDGE):
        raise ValueError('invalid preview dimensions')
    rgba = picture.convertToFormat(QImage.Format.Format_RGBA8888)
    if rgba.isNull():
        raise ValueError('channel conversion')
    png = channel_png(bytes(rgba.constBits()), rgba.width(), rgba.height(), mode)
    return prefix + base64.b64encode(png).decode('ascii')
