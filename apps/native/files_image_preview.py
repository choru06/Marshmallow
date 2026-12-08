"""Decode bounded raster input or display an extracted Blender thumbnail."""
import base64
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImageReader

from .files_preview import read_preview

MAX_PIXELS = 16_000_000
MAX_EDGE = 1024


def load_preview(path, expected, *, max_edge=MAX_EDGE):
    result = read_preview(path, expected)
    if result['kind'] == 'text':
        return result
    if 'blendVersion' in result and max_edge == MAX_EDGE:
        return {'kind': 'image', 'width': result['width'], 'height': result['height'],
                'blendVersion': result['blendVersion'], 'blendCompression': result.get('blendCompression', ''),
                'source': 'data:image/png;base64,' + base64.b64encode(result['data']).decode('ascii')}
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
    if max(size.width(), size.height()) > max_edge:
        scaled = size.scaled(QSize(max_edge, max_edge), Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(QSize(max(1, scaled.width()), max(1, scaled.height())))
    picture = reader.read()
    if picture.isNull() or max(picture.width(), picture.height()) > max_edge:
        raise ValueError('image decode')
    encoded = QByteArray()
    output = QBuffer(encoded)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly) or not picture.save(output, 'PNG'):
        raise ValueError('image encoding')
    return {'kind': 'image', 'width': size.width(), 'height': size.height(),
            'source': 'data:image/png;base64,' + bytes(encoded.toBase64()).decode('ascii')}


def load_thumbnail(path, expected):
    """Use a separate small raster, never a full preview in each grid cell."""
    result = load_preview(path, expected, max_edge=128)
    if result.get('kind') != 'image':
        raise ValueError('not a thumbnail')
    return result
