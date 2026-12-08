"""Decode only bounded PNG/JPEG input on the file browser's worker."""
import base64

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader

from .files_preview import (read_preview, channel_png, image_preview_info,
                            MAX_PREVIEW_EDGE, MAX_FULL_PIXELS, MAX_JPEG_EDGE,
                            preview_dimensions_allowed, jpeg_single_scan_dimensions)

from .files_png_preview import png_dimensions, progressive_png_preview

MAX_EDGE = MAX_PREVIEW_EDGE


def load_preview(path, expected, *, publish=None, cancelled=None):
    result = read_preview(path, expected, cancelled=cancelled)
    if result['kind'] == 'text':
        return result
    data, image_format = result['data'], result['format']
    file_bytes = len(data)
    del result
    if image_format == 'png':
        original_width, original_height = png_dimensions(data)
        if original_width * original_height > MAX_FULL_PIXELS:
            def image_result(decoded, sampling):
                encoded, width, height, alpha = decoded
                info = image_preview_info(original_width, original_height, width, height,
                                          file_bytes, image_format, alpha, streamed_png=True)
                info['sampling'] = sampling
                return {'kind': 'image', 'width': original_width, 'height': original_height,
                        'imageInfo': info,
                        'source': 'data:image/png;base64,' + base64.b64encode(encoded).decode('ascii')}

            fast_callback = (lambda decoded: publish(image_result(decoded, 'nearest'))) if publish is not None else None
            decoded = progressive_png_preview(data, publish=fast_callback, cancelled=cancelled)
            del data
            return image_result(decoded, 'box')
    raw = QByteArray(data)
    buffer = QBuffer(raw)
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError('image buffer')
    reader = QImageReader(buffer, QByteArray(image_format.encode('ascii')))
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    size = reader.size()
    width, height = size.width(), size.height()
    if not size.isValid() or width < 1 or height < 1:
        raise ValueError('image dimensions')
    native_scaled = single_scan = False
    if width * height > MAX_FULL_PIXELS and image_format == 'jpeg' and max(width, height) <= MAX_JPEG_EDGE:
        native_scaled = reader.supportsOption(QImageIOHandler.ImageOption.ScaledSize)
        single_scan = native_scaled and jpeg_single_scan_dimensions(data) == (width, height)
    if not preview_dimensions_allowed(width, height, image_format, native_scaled, single_scan):
        raise ValueError('image dimensions')
    # The QByteArray owns the compressed input now. Release the Python copy
    # before pixel allocation, and release the Qt input before PNG encoding.
    del data
    if max(width, height) > MAX_EDGE:
        scaled = size.scaled(QSize(MAX_EDGE, MAX_EDGE), Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(QSize(max(1, scaled.width()), max(1, scaled.height())))
    picture = reader.read()
    del reader, buffer, raw
    if picture.isNull() or max(picture.width(), picture.height()) > MAX_EDGE:
        raise ValueError('image decode')
    encoded = QByteArray()
    output = QBuffer(encoded)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly) or not picture.save(output, 'PNG'):
        raise ValueError('image encoding')
    info = image_preview_info(size.width(), size.height(), picture.width(), picture.height(),
                              file_bytes, image_format, picture.hasAlphaChannel())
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
