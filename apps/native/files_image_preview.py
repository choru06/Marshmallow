"""Decode bounded raster input or display an extracted Blender thumbnail."""
import base64
from math import gcd

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from .files_preview import channel_png, check_preview_cancel, read_preview

MAX_PIXELS = 16_000_000
MAX_EDGE = 1024


def load_preview(path, expected, *, max_edge=MAX_EDGE, cancelled=None):
    result = read_preview(path, expected, cancelled=cancelled)
    check_preview_cancel(cancelled)
    if result['kind'] == 'text':
        return result
    # The BLEND extractor generates a validated RGBA PNG itself. If it
    # already fits the requested edge, do not decode and encode it again.
    if 'blendVersion' in result and max(result['width'], result['height']) <= max_edge:
        preview = {'kind': 'image', 'width': result['width'], 'height': result['height'],
                   'source': 'data:image/png;base64,' + base64.b64encode(result['data']).decode('ascii')}
        if max_edge == MAX_EDGE:
            preview.update(blendVersion=result['blendVersion'], blendCompression=result.get('blendCompression', ''))
        return preview
    return _decode_raster(result, max_edge, cancelled=cancelled)


def _decode_raster(result, max_edge, *, cancelled=None):
    data = result.pop('data')
    file_bytes = len(data)
    raw = QByteArray(data)
    del data
    buffer = QBuffer(raw)
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError('image buffer')
    reader = QImageReader(buffer, QByteArray(result['format'].encode('ascii')))
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.width() < 1 or size.height() < 1 or size.width() * size.height() > MAX_PIXELS:
        raise ValueError('image dimensions')
    if max(size.width(), size.height()) > max_edge:
        scaled = size.scaled(QSize(max_edge, max_edge), Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(QSize(max(1, scaled.width()), max(1, scaled.height())))
    check_preview_cancel(cancelled)
    picture = reader.read()
    del reader, buffer, raw
    check_preview_cancel(cancelled)
    if picture.isNull() or max(picture.width(), picture.height()) > max_edge:
        raise ValueError('image decode')
    encoded = QByteArray()
    output = QBuffer(encoded)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly) or not picture.save(output, 'PNG'):
        raise ValueError('image encoding')
    width, height = size.width(), size.height()
    result_map = {'kind': 'image', 'width': width, 'height': height,
                  'source': 'data:image/png;base64,' + bytes(encoded.toBase64()).decode('ascii')}
    if max_edge == MAX_EDGE:
        divisor = gcd(width, height)
        result_map['imageInfo'] = {
            'previewWidth': picture.width(), 'previewHeight': picture.height(),
            'format': result['format'].upper(), 'fileBytes': file_bytes,
            'previewHasAlpha': picture.hasAlphaChannel(),
            'aspectRatio': f'{width // divisor}:{height // divisor}',
            'powerOfTwo': not (width & (width - 1) or height & (height - 1)),
        }
    return result_map


def load_preview_channel(source, mode):
    # Read only the bounded PNG already produced by the preview worker.
    prefix = 'data:image/png;base64,'
    if not source.startswith(prefix) or len(source) > 8 * 1024 * 1024:
        raise ValueError('invalid preview source')
    raw = QByteArray(base64.b64decode(source[len(prefix):], validate=True))
    buffer = QBuffer(raw)
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError('invalid preview buffer')
    reader = QImageReader(buffer, QByteArray(b'png'))
    size = reader.size()
    if not (1 <= size.width() <= MAX_EDGE and 1 <= size.height() <= MAX_EDGE):
        raise ValueError('invalid preview dimensions')
    rgba = reader.read().convertToFormat(QImage.Format.Format_RGBA8888)
    if rgba.isNull():
        raise ValueError('channel conversion')
    png = channel_png(bytes(rgba.constBits()), rgba.width(), rgba.height(), mode)
    return prefix + base64.b64encode(png).decode('ascii')


def load_thumbnail(path, expected, *, cancelled=None):
    """Use a separate small raster, never a full preview in each grid cell."""
    result = load_preview(path, expected, max_edge=128, cancelled=cancelled)
    if result.get('kind') != 'image':
        raise ValueError('not a thumbnail')
    return result
