"""Decode bounded raster input or display an extracted Blender thumbnail."""
import base64

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageIOHandler, QImageReader

from .files_preview import (PreviewError, channel_png, check_preview_cancel, read_preview,
                            image_preview_info, MAX_FULL_PIXELS, MAX_JPEG_EDGE,
                            MAX_PREVIEW_EDGE, preview_dimensions_allowed,
                            jpeg_single_scan_dimensions, preview_kind)
from .files_png_preview import png_dimensions, progressive_png_preview, stream_png_preview

MAX_PIXELS = MAX_FULL_PIXELS
MAX_EDGE = MAX_PREVIEW_EDGE


def load_preview(path, expected, *, max_edge=MAX_EDGE, publish=None, cancelled=None):
    if type(max_edge) is not int or not 1 <= max_edge <= MAX_EDGE:
        raise ValueError('invalid preview edge')
    if max_edge < MAX_EDGE and preview_kind(path) == 'blend':
        result = read_preview(path, expected, cancelled=cancelled, blend_raw_above=max_edge)
    else:
        result = read_preview(path, expected, cancelled=cancelled)
    check_preview_cancel(cancelled)
    if result.get('format') == 'rgba-bottom-up':
        return _decode_blend_rgba(result, max_edge, cancelled=cancelled)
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
    if result['format'] == 'png':
        width, height = png_dimensions(result['data'])
        if width * height > MAX_FULL_PIXELS:
            data = result.pop('data')

            def image_result(decoded, sampling):
                encoded, preview_width, preview_height, alpha = decoded
                preview = {'kind': 'image', 'width': width, 'height': height,
                           'source': 'data:image/png;base64,' + base64.b64encode(encoded).decode('ascii')}
                if max_edge == MAX_EDGE:
                    preview['imageInfo'] = image_preview_info(
                        width, height, preview_width, preview_height, len(data), 'png', alpha,
                        streamed_png=True)
                    preview['imageInfo']['sampling'] = sampling
                return preview

            if max_edge != MAX_EDGE:
                # Thumbnail bins can exceed the box sampler's 16-row bound.
                # Keep their 128px contract and use one nearest-sample pass.
                decoded = stream_png_preview(data, max_edge, cancelled=cancelled)
                check_preview_cancel(cancelled)
                return image_result(decoded, 'nearest')
            fast_callback = (lambda decoded: publish(image_result(decoded, 'nearest'))) if publish else None
            decoded = progressive_png_preview(data, max_edge, publish=fast_callback, cancelled=cancelled)
            check_preview_cancel(cancelled)
            return image_result(decoded, 'box')
    return _decode_raster(result, max_edge, cancelled=cancelled)


def _decode_blend_rgba(result, max_edge, *, cancelled=None):
    # Only validated saved BLEND pixels reach this internal lane. Avoid a
    # full-size PNG encode/decode round trip; retain the bytes until scaling
    # has detached the small QImage from their backing storage.
    width, height = result['width'], result['height']
    data = result['data']
    if (not 1 <= width <= MAX_EDGE or not 1 <= height <= MAX_EDGE
            or len(data) != width * height * 4):
        raise ValueError('blend thumbnail dimensions')
    check_preview_cancel(cancelled)
    picture = QImage(data, width, height, width * 4, QImage.Format.Format_RGBA8888)
    if picture.isNull():
        raise ValueError('blend thumbnail decode')
    target = QSize(width, height).scaled(QSize(max_edge, max_edge), Qt.AspectRatioMode.KeepAspectRatio)
    # Scale before reversing the bottom-up rows, so only the small image
    # needs a vertical flip. Keep Qt's smooth resampling for the grid.
    scaled = picture.scaled(QSize(max(1, target.width()), max(1, target.height())),
                            Qt.AspectRatioMode.IgnoreAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
    check_preview_cancel(cancelled)
    picture = scaled.flipped(Qt.Orientation.Vertical)
    if picture.isNull() or max(picture.width(), picture.height()) > max_edge:
        raise ValueError('blend thumbnail scaling')
    encoded = QByteArray()
    output = QBuffer(encoded)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly) or not picture.save(output, 'PNG'):
        raise ValueError('image encoding')
    check_preview_cancel(cancelled)
    return {'kind': 'image', 'width': width, 'height': height,
            'source': 'data:image/png;base64,' + bytes(encoded.toBase64()).decode('ascii')}


def _decode_raster(result, max_edge, *, cancelled=None):
    data = result.pop('data')
    file_bytes = len(data)
    raw = QByteArray(data)
    buffer = QBuffer(raw)
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        raise ValueError('image buffer')
    reader = QImageReader(buffer, QByteArray(result['format'].encode('ascii')))
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    size = reader.size()
    width, height = size.width(), size.height()
    if not size.isValid() or width < 1 or height < 1:
        # Unreadable header, not an oversized image.
        raise PreviewError('corrupt', 'image dimensions')
    native_scaled = single_scan = False
    if width * height > MAX_FULL_PIXELS and result['format'] == 'jpeg' and max(width, height) <= MAX_JPEG_EDGE:
        native_scaled = reader.supportsOption(QImageIOHandler.ImageOption.ScaledSize)
        single_scan = native_scaled and jpeg_single_scan_dimensions(data) == (width, height)
    if not preview_dimensions_allowed(width, height, result['format'], native_scaled, single_scan):
        raise ValueError('image dimensions')
    del data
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
        result_map['imageInfo'] = image_preview_info(
            width, height, picture.width(), picture.height(), file_bytes,
            result['format'], picture.hasAlphaChannel())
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
