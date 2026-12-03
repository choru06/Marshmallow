#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Self-contained themed app icons; no writes and no network access.

SVG generation needs only Python's standard library. PNG export is an optional
PySide6/QtSvg operation. Callers own catalog selection, persistence and rollback.
Only the default badge preserves the original logo's colors; engraved and
monogram are explicit alternatives, never an automatic replacement.
"""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import gzip
import io
import math
import os
from pathlib import Path
import re
import stat
import struct
import unicodedata
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET
import zlib

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
XML = "http://www.w3.org/XML/1998/namespace"
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_RENDER_BYTES = 4 * 1024 * 1024
MAX_DIMENSION = 2048
MAX_NODES = 4096
MAX_DEPTH = 32
MAX_EXPANDED_NODES = 16384
MAX_COORDINATE = 1000000
STYLES = ("badge", "engraved", "monogram")
PALETTE_KEYS = ("paper", "card", "tint", "berry", "ink", "secondary")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_LENGTH = re.compile(rf"^\s*({_NUMBER})(px|pt|pc|mm|cm|in|%)?\s*$")
# A local SVG identifier cannot contain whitespace or parentheses. Keeping
# those characters out of the payload also makes malformed URLs linear to
# reject instead of backtracking across overlapping whitespace groups.
_URL = re.compile(r"url\s*\(\s*(['\"]?)([^()\s'\"]+)\1\s*\)", re.I)
_TAGS = {
    "svg", "g", "defs", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "text", "tspan", "linearGradient", "radialGradient", "stop", "clipPath", "mask", "use",
    "symbol", "title", "desc", "image", "style", "filter", "feColorMatrix", "feComposite",
    "feFlood", "feGaussianBlur", "feOffset", "feMerge", "feMergeNode",
}
_FORBIDDEN_TAGS = {"script", "foreignObject", "animate", "animateTransform", "animateMotion",
                   "animateColor", "set", "discard", "audio", "video", "iframe", "feImage"}
_PAINT = {
    "fill", "fill-rule", "fill-opacity", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
    "stroke-miterlimit", "stroke-dasharray", "stroke-dashoffset", "stroke-opacity", "opacity", "color",
    "stop-color", "stop-opacity", "clip-rule", "clip-path", "mask", "filter", "display", "visibility",
    "font-family", "font-size", "font-weight", "font-style", "font-variant", "font-stretch",
    "text-anchor", "text-decoration", "letter-spacing", "word-spacing", "dominant-baseline",
    "alignment-baseline", "baseline-shift", "vector-effect", "paint-order", "color-interpolation",
    "color-interpolation-filters", "shape-rendering", "text-rendering", "image-rendering",
    "flood-color", "flood-opacity",
    "enable-background", "overflow", "marker", "marker-start", "marker-mid", "marker-end",
    "isolation", "mix-blend-mode",
}
_ATTRIBUTES = _PAINT | {
    "id", "class", "style", "version", "baseProfile", "x", "y", "width", "height", "viewBox",
    "preserveAspectRatio", "transform", "d", "points", "x1", "x2", "y1", "y2", "cx", "cy",
    "r", "rx", "ry", "fx", "fy", "fr", "dx", "dy", "offset", "gradientUnits", "gradientTransform",
    "spreadMethod", "clipPathUnits", "maskUnits", "maskContentUnits", "filterUnits", "primitiveUnits",
    "in", "in2", "result", "type", "values", "operator", "k1", "k2", "k3", "k4", "stdDeviation",
    "textLength", "lengthAdjust", "rotate", "overflow",
    "role", "aria-label", "aria-hidden", "focusable", "enable-background",
}
_NUMERIC_ATTRIBUTES = {
    "x", "y", "width", "height", "viewBox", "transform", "d", "points", "x1", "x2", "y1", "y2",
    "cx", "cy", "r", "rx", "ry", "fx", "fy", "fr", "dx", "dy", "offset", "gradientTransform",
    "values", "k1", "k2", "k3", "k4", "stdDeviation", "textLength", "rotate", "stroke-width",
    "stroke-miterlimit", "stroke-dasharray", "stroke-dashoffset", "font-size", "enable-background",
}
_METADATA_NAMESPACES = {
    "http://www.inkscape.org/namespaces/inkscape", "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
    "http://purl.org/dc/elements/1.1/", "http://creativecommons.org/ns#",
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
}
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XLINK)


class IconError(ValueError):
    """A bounded, actionable validation/render error with a stable machine code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SourceIcon:
    data: bytes
    kind: str
    width: float
    height: float


def _error(code, message):
    raise IconError(code, message)


def _split_name(name):
    if name.startswith("{"):
        return tuple(name[1:].split("}", 1))
    return "", name


def _size(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 32 <= value <= 512:
        _error("invalid-size", "Icon size must be an integer between 32 and 512 pixels.")
    return value


def _local_path(value):
    try:
        raw = os.fspath(value)
    except TypeError:
        _error("invalid-path", "Choose a local SVG, SVGZ or PNG file.")
    if not isinstance(raw, str) or not raw or "\0" in raw:
        _error("invalid-path", "The icon path is invalid.")
    if raw.startswith("file:"):
        parts = urlsplit(raw)
        if parts.scheme != "file" or parts.netloc or parts.query or parts.fragment:
            _error("invalid-path", "Only local file:/// icon URLs are supported.")
        raw = unquote(parts.path)
    path = Path(raw)
    if not path.is_absolute() or "\0" in raw:
        _error("invalid-path", "The icon path must be absolute and local.")
    return path


def load_icon(path, *, allowed_roots=()) -> SourceIcon:
    """Read and validate a catalog-selected local icon without changing its file.

    Symlinks are resolved before checking optional approved roots. A final
    O_NOFOLLOW open and regular-file check prevent links/devices/FIFOs from
    being read as icons. XPM and other formats produce an explicit error.
    """
    try:
        selected = _local_path(path).resolve(strict=True)
        roots = [_local_path(root).resolve(strict=True) for root in allowed_roots]
        if roots and not any(selected == root or root in selected.parents for root in roots):
            _error("outside-root", "The icon is outside the approved application directories.")
        if selected.suffix.lower() not in {".svg", ".svgz", ".png"}:
            _error("unsupported-format", "Use an SVG or PNG original, or choose the monogram style.")
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        descriptor = os.open(selected, flags)
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                _error("invalid-file", "The original icon must be a regular file.")
            if not 0 < info.st_size <= MAX_SOURCE_BYTES:
                _error("source-too-large", "The original icon must be between 1 byte and 2 MiB.")
            content = handle.read(MAX_SOURCE_BYTES + 1)
        if len(content) > MAX_SOURCE_BYTES:
            _error("source-too-large", "The original icon exceeds 2 MiB.")
        if selected.suffix.lower() == ".svgz":
            try:
                with gzip.GzipFile(fileobj=io.BytesIO(content)) as compressed:
                    content = compressed.read(MAX_SOURCE_BYTES + 1)
            except (OSError, EOFError, zlib.error):
                _error("invalid-svg", "The compressed SVG could not be read.")
            if len(content) > MAX_SOURCE_BYTES:
                _error("source-too-large", "The uncompressed SVG exceeds 2 MiB.")
        if selected.suffix.lower() == ".png":
            cleaned, width, height = _clean_png(content)
            return SourceIcon(cleaned, "png", width, height)
        cleaned, width, height = _clean_svg(content)
        return SourceIcon(cleaned, "svg", width, height)
    except IconError:
        raise
    except IsADirectoryError:
        _error("invalid-file", "The original icon must be a regular file.")
    except (OSError, ValueError, RuntimeError):
        _error("unreadable-source", "The original icon is missing or cannot be read.")


def _png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)


def _clean_png(content):
    """Check PNG structure and bounded scanlines, then drop non-pixel metadata."""
    if not isinstance(content, bytes) or len(content) > MAX_SOURCE_BYTES or not content.startswith(PNG_SIGNATURE):
        _error("invalid-png", "The original is not a supported PNG image.")
    position, chunks, image_data = 8, [], []
    header = palette = transparency = None
    ended = idat_ended = False
    while position < len(content):
        if position + 12 > len(content):
            _error("invalid-png", "The PNG contains a truncated chunk.")
        length = struct.unpack_from(">I", content, position)[0]
        kind = content[position + 4:position + 8]
        end = position + length + 12
        if end > len(content) or len(kind) != 4 or not all(65 <= char <= 90 or 97 <= char <= 122 for char in kind):
            _error("invalid-png", "The PNG chunk structure is invalid.")
        payload = content[position + 8:end - 4]
        crc = struct.unpack_from(">I", content, end - 4)[0]
        if binascii.crc32(kind + payload) & 0xFFFFFFFF != crc:
            _error("invalid-png", "The PNG checksum is invalid.")
        if header is None and kind != b"IHDR":
            _error("invalid-png", "The PNG must begin with its image header.")
        if kind == b"IHDR":
            if header is not None or length != 13:
                _error("invalid-png", "The PNG image header is invalid.")
            header = payload
        elif kind == b"PLTE":
            if palette is not None or image_data or not 0 < length <= 768 or length % 3:
                _error("invalid-png", "The PNG palette is invalid.")
            palette = payload
        elif kind == b"tRNS":
            if transparency is not None or image_data:
                _error("invalid-png", "The PNG transparency chunk is invalid.")
            transparency = payload
        elif kind == b"IDAT":
            if idat_ended:
                _error("invalid-png", "PNG image data must be consecutive.")
            image_data.append(payload)
        elif kind == b"IEND":
            if payload or not image_data or end != len(content):
                _error("invalid-png", "The PNG end marker is invalid.")
            ended = True
            break
        elif kind in {b"acTL", b"fcTL", b"fdAT"}:
            _error("animated-source", "Choose a static PNG or SVG original.")
        elif not kind[0] & 32:
            _error("invalid-png", "The PNG uses an unsupported required chunk.")
        if image_data and kind != b"IDAT":
            idat_ended = True
        position = end
    if not ended or header is None:
        _error("invalid-png", "The PNG is incomplete.")
    width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", header)
    valid_depths = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}
    if not 1 <= width <= MAX_DIMENSION or not 1 <= height <= MAX_DIMENSION:
        _error("source-dimensions", "Original raster icons must be at most 2048 × 2048 pixels.")
    if color not in valid_depths or depth not in valid_depths[color] or compression or filtering or interlace not in (0, 1):
        _error("invalid-png", "The PNG pixel format is invalid.")
    if color == 3 and (palette is None or len(palette) // 3 > 2 ** depth):
        _error("invalid-png", "The indexed PNG is missing a valid palette.")
    if color in (0, 4) and palette is not None:
        _error("invalid-png", "A grayscale PNG cannot contain a palette.")
    if transparency is not None:
        if color == 0 and len(transparency) != 2 or color == 2 and len(transparency) != 6 or color == 3 and not 0 < len(transparency) <= len(palette or b"") // 3 or color in (4, 6):
            _error("invalid-png", "The PNG transparency values are invalid.")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    passes = [(0, 0, 1, 1)] if interlace == 0 else [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
    rows = []
    for start_x, start_y, step_x, step_y in passes:
        pass_width = max(0, (width - start_x + step_x - 1) // step_x)
        pass_height = max(0, (height - start_y + step_y - 1) // step_y)
        if pass_width and pass_height:
            rows.extend([1 + (pass_width * channels * depth + 7) // 8] * pass_height)
    expected = sum(rows)
    try:
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(b"".join(image_data), expected + 1)
        if len(pixels) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
            _error("invalid-png", "The PNG image data has an invalid decompressed size.")
    except zlib.error:
        _error("invalid-png", "The PNG image data could not be decoded.")
    offset = 0
    for row_length in rows:
        if pixels[offset] > 4:
            _error("invalid-png", "The PNG row filter is invalid.")
        offset += row_length
    chunks.append(_png_chunk(b"IHDR", header))
    if palette is not None:
        chunks.append(_png_chunk(b"PLTE", palette))
    if transparency is not None:
        chunks.append(_png_chunk(b"tRNS", transparency))
    chunks.extend((_png_chunk(b"IDAT", b"".join(image_data)), _png_chunk(b"IEND", b"")))
    return PNG_SIGNATURE + b"".join(chunks), width, height


def _length(value, default=None):
    match = _LENGTH.fullmatch(value or "")
    if not match or match[2] == "%":
        return default
    number = float(match[1])
    factor = {None: 1, "px": 1, "pt": 96 / 72, "pc": 16, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96}[match[2]]
    return number * factor


def _svg_dimensions(root):
    view_box = root.get("viewBox")
    if view_box:
        parts = re.split(r"[\s,]+", view_box.strip())
        if len(parts) != 4 or any(not re.fullmatch(_NUMBER, part) for part in parts):
            _error("invalid-svg", "The SVG viewBox is invalid.")
        x, y, width, height = map(float, parts)
        if not all(math.isfinite(value) and abs(value) <= 100000 for value in (x, y, width, height)):
            _error("source-dimensions", "The SVG viewBox is too large.")
    else:
        width, height = _length(root.get("width")), _length(root.get("height"))
    if width is None or height is None or not 0 < width <= 100000 or not 0 < height <= 100000:
        _error("source-dimensions", "The SVG needs a finite, positive width and height or viewBox.")
    if not view_box:
        root.set("viewBox", f"0 0 {width:g} {height:g}")
    return width, height


def _safe_value(value):
    if len(value) > 131072 or any(ord(char) < 32 and char not in "\n\r\t" for char in value):
        _error("invalid-svg", "An SVG attribute exceeds the supported limits.")
    # CSS escapes and imports are unnecessary for icon artwork and can disguise
    # resource URLs. This check runs after XML character references are decoded.
    if "\\" in value or "@" in value or re.search(r"(?:javascript|vbscript|https?|file|data)\s*:", value, re.I):
        _error("external-reference", "SVG icons must not reference external resources or scripts.")
    matches = list(_URL.finditer(value))
    without_urls = _URL.sub("", value)
    if re.search(r"url\s*\(", without_urls, re.I):
        _error("external-reference", "The SVG contains an invalid resource reference.")
    for match in matches:
        if not match[2].strip().startswith("#") or len(match[2].strip()) < 2:
            _error("external-reference", "Only local #id references are allowed in SVG icons.")
    return value


def _check_numeric_value(name, value):
    if name in _NUMERIC_ATTRIBUTES:
        for number in re.findall(_NUMBER, value):
            parsed = float(number)
            if not math.isfinite(parsed) or abs(parsed) > MAX_COORDINATE:
                _error("svg-complexity", "An SVG coordinate exceeds the supported bounds.")


def _strip_css_comments(value):
    parts, cursor = [], 0
    while True:
        begin = value.find("/*", cursor)
        if begin < 0:
            parts.append(value[cursor:])
            break
        end = value.find("*/", begin + 2)
        if end < 0:
            _error("invalid-svg", "The SVG style comment is invalid.")
        parts.append(value[cursor:begin])
        cursor = end + 2
    value = "".join(parts)
    if "*/" in value:
        _error("invalid-svg", "The SVG style comment is invalid.")
    return value


def _declarations(value):
    value = _strip_css_comments(value)
    declarations = []
    for part in value.split(";"):
        if not part.strip():
            continue
        if ":" not in part:
            _error("invalid-svg", "The SVG style declaration is invalid.")
        key, item = (bit.strip() for bit in part.split(":", 1))
        if key.startswith("-inkscape-"):
            continue
        if key not in _PAINT:
            _error("unsupported-svg", "The SVG uses a style property outside the static icon subset.")
        item = _safe_value(item)
        # Presentation attributes and equivalent CSS declarations must obey
        # the same limits, including styles copied from a class or ID rule.
        _check_numeric_value(key, item)
        declarations.append(f"{key}:{item}")
    return ";".join(declarations)


def _stylesheet(value):
    value = _strip_css_comments(value or "")
    _safe_value(value)
    result, cursor = [], 0
    rule_pattern = re.compile(r"([^{}]+)\{([^{}]*)\}")
    while value[cursor:].strip():
        # Search would retry the whole remaining selector at every offset
        # when a malformed stylesheet omits its opening brace (quadratic).
        # Rules must be contiguous, so consume exactly the next rule instead.
        rule = rule_pattern.match(value, cursor)
        if rule is None:
            _error("unsupported-svg", "The SVG stylesheet contains an unsupported rule.")
        if len(result) >= 256:
            _error("svg-complexity", "The SVG contains too many style rules.")
        selectors = [selector.strip() for selector in rule[1].split(",")]
        if any(not re.fullmatch(r"(?:\*|[A-Za-z][\w-]*)?(?:[.#][\w-]+)*", selector) or not selector for selector in selectors):
            _error("unsupported-svg", "Only simple SVG type, class and ID selectors are supported.")
        result.append(",".join(selectors) + "{" + _declarations(rule[2]) + "}")
        cursor = rule.end()
    return "".join(result)


def _inline_styles(root, limit):
    """Keep original CSS inside its logo instead of restyling our badge frame."""
    nodes = list(root.iter())
    sheets = [node for node in nodes if node.tag == f"{{{SVG}}}style"]
    if not sheets:
        return
    rules = []
    for sheet in sheets:
        for rule in re.finditer(r"([^{}]+)\{([^{}]*)\}", sheet.text or ""):
            declarations = [part.split(":", 1) for part in rule[2].split(";") if part]
            for selector in rule[1].split(","):
                if len(rules) >= 256:
                    _error("svg-complexity", "The SVG contains too many style selectors.")
                tag = re.match(r"^[A-Za-z][\w-]*|^\*", selector)
                qualifiers = re.findall(r"([.#])([\w-]+)", selector)
                specificity = (sum(kind == "#" for kind, _ in qualifiers), sum(kind == "." for kind, _ in qualifiers), int(bool(tag and tag[0] != "*")))
                rules.append((tag[0] if tag else None, qualifiers, specificity, declarations))
    expanded_style_bytes = 0
    for node in nodes:
        if node in sheets:
            continue
        values = {}
        classes = set(node.get("class", "").split())
        for order, (tag, qualifiers, specificity, declarations) in enumerate(rules):
            if tag not in (None, "*", _split_name(node.tag)[1]):
                continue
            if any(node.get("id") != name if kind == "#" else name not in classes for kind, name in qualifiers):
                continue
            for key, value in declarations:
                important = value.endswith("!important")
                rank = (important, 0, specificity, order)
                if key not in values or rank >= values[key][0]:
                    values[key] = (rank, value[:-10].rstrip() if important else value)
        for part in node.get("style", "").split(";"):
            if not part:
                continue
            key, value = part.split(":", 1)
            important = value.endswith("!important")
            rank = (important, 1, (0, 0, 0), 0)
            if key not in values or rank >= values[key][0]:
                values[key] = (rank, value[:-10].rstrip() if important else value)
        if values:
            inline = ";".join(f"{key}:{entry[1]}" for key, entry in values.items())
            expanded_style_bytes += len(inline.encode("utf-8"))
            if expanded_style_bytes > limit:
                _error("svg-complexity", "The SVG stylesheet expands beyond the icon size limit.")
            node.set("style", inline)
    for parent in nodes:
        for child in list(parent):
            if child in sheets:
                parent.remove(child)


def _clean_svg(content, *, limit=MAX_SOURCE_BYTES, max_nodes=MAX_NODES, max_depth=MAX_DEPTH,
               max_expanded_nodes=MAX_EXPANDED_NODES, allow_metadata=True):
    if not isinstance(content, bytes) or not 0 < len(content) <= limit:
        _error("source-too-large", "The SVG exceeds its supported size limit.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeError:
        _error("invalid-svg", "SVG originals must use UTF-8 encoding.")
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.I):
        _error("unsafe-svg", "SVG document types and entities are not allowed.")
    text = re.sub(r"^\s*<\?xml\s+[^?]*\?>", "", text, count=1)
    if "<?" in text:
        _error("unsafe-svg", "SVG processing instructions are not allowed.")
    try:
        root = ET.fromstring(text)
    except (ET.ParseError, ValueError):
        _error("invalid-svg", "The SVG XML could not be parsed.")
    if _split_name(root.tag) not in ((SVG, "svg"), ("", "svg")):
        _error("invalid-svg", "The original must have an SVG root element.")
    width, height = _svg_dimensions(root)
    count, ids = 0, {}

    def clean(node, depth):
        nonlocal count
        count += 1
        if count > max_nodes or depth > max_depth or len(node.attrib) > 64:
            _error("svg-complexity", "The SVG is too complex for a local app icon.")
        namespace, tag = _split_name(node.tag)
        if tag in _FORBIDDEN_TAGS:
            _error("unsafe-svg", "Only static SVG artwork is allowed.")
        if tag == "metadata" or namespace in _METADATA_NAMESPACES:
            if not allow_metadata:
                _error("unsafe-svg", "Generated icons must not contain unvalidated source metadata.")
            return False
        if namespace not in ("", SVG) or tag not in _TAGS:
            _error("unsupported-svg", "The SVG uses an element outside the static icon subset.")
        if tag == "svg" and depth != 1:
            _error("unsupported-svg", "Nested SVG viewports are not supported; choose a PNG original.")
        node.tag = f"{{{SVG}}}{tag}"
        attributes = {}
        for key, value in node.attrib.items():
            attr_namespace, name = _split_name(key)
            if name.lower().startswith("on") or attr_namespace == XML and name == "base":
                _error("unsafe-svg", "SVG event handlers and base URLs are not allowed.")
            if attr_namespace in _METADATA_NAMESPACES or name.startswith("data-"):
                continue
            if name == "href" and attr_namespace in ("", XLINK):
                if tag == "image":
                    if not value.startswith("data:image/png;base64,"):
                        _error("external-reference", "SVG images must be embedded static PNG data.")
                    try:
                        data = base64.b64decode(value[22:], validate=True)
                    except (ValueError, binascii.Error):
                        _error("invalid-png", "The SVG contains invalid embedded PNG data.")
                    png, _, _ = _clean_png(data)
                    attributes[f"{{{XLINK}}}href"] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
                elif not value.startswith("#") or len(value) < 2 or len(value) > 257:
                    _error("external-reference", "Only local #id SVG references are allowed.")
                else:
                    attributes[f"{{{XLINK}}}href"] = value
                continue
            if attr_namespace == XML and name == "space":
                if value not in ("default", "preserve"):
                    _error("invalid-svg", "The SVG text spacing value is invalid.")
                attributes[key] = value
                continue
            if attr_namespace:
                _error("unsupported-svg", "The SVG contains an unsupported namespaced attribute.")
            if name not in _ATTRIBUTES:
                _error("unsupported-svg", "The SVG uses an attribute outside the static icon subset.")
            _check_numeric_value(name, value)
            if name == "id":
                if not value or len(value) > 256 or re.search(r"[\s\"'<>(){}]", value) or value in ids:
                    _error("invalid-svg", "SVG identifiers must be unique and bounded.")
                ids[value] = node
            attributes[name] = _declarations(value) if name == "style" else _safe_value(value)
        node.attrib.clear()
        node.attrib.update(attributes)
        if tag == "style":
            node.text = _stylesheet(node.text)
        elif tag not in {"text", "tspan", "title", "desc"}:
            node.text = None
        elif node.text and len(node.text) > 4096:
            _error("svg-complexity", "The SVG contains too much text.")
        if tag == "filter" or tag == "mask":
            units = node.get("filterUnits" if tag == "filter" else "maskUnits", "objectBoundingBox")
            if units not in {"objectBoundingBox", "userSpaceOnUse"}:
                _error("invalid-svg", "The SVG effect units are invalid.")
            for name in ("x", "y", "width", "height"):
                if node.get(name) is None:
                    continue
                match = _LENGTH.fullmatch(node.get(name))
                bound = 800 if match and match[2] == "%" else 8 if units == "objectBoundingBox" else 4 * max(width, height)
                if not match or not math.isfinite(float(match[1])) or abs(float(match[1])) > bound:
                    _error("svg-complexity", "The SVG effect region is too large.")
        if tag == "feGaussianBlur":
            numbers = re.split(r"[\s,]+", node.get("stdDeviation", "0").strip())
            if len(numbers) > 2 or any(not re.fullmatch(_NUMBER, number) or not 0 <= float(number) <= min(64, max(width, height) / 2) for number in numbers):
                _error("svg-complexity", "The SVG blur exceeds the icon rendering limit.")
        for child in list(node):
            if not clean(child, depth + 1):
                node.remove(child)
            else:
                child.tail = None if tag not in {"text", "tspan"} else child.tail
        return True

    clean(root, 1)
    _inline_styles(root, limit)
    ids = {node.get("id"): node for node in root.iter() if node.get("id")}
    _check_references(root, ids, max_depth=max_depth, max_expanded_nodes=max_expanded_nodes)
    # Isolate application-provided IDs from the surrounding generated surface.
    mapping = {old: f"logo-{index}" for index, old in enumerate(ids)}

    def local_url(match):
        old = match[2].strip()[1:]
        if old not in mapping:
            _error("invalid-svg", "The SVG refers to an unknown local resource.")
        return f"url(#{mapping[old]})"

    for node in root.iter():
        if node.get("id"):
            node.set("id", mapping[node.get("id")])
        for key, value in list(node.attrib.items()):
            if key == f"{{{XLINK}}}href" and value.startswith("#"):
                if value[1:] not in mapping:
                    _error("invalid-svg", "The SVG refers to an unknown local resource.")
                node.set(key, "#" + mapping[value[1:]])
            elif not value.startswith("data:image/png;base64,"):
                node.set(key, _URL.sub(local_url, value))
        if node.tag == f"{{{SVG}}}style":
            sheet = _URL.sub(local_url, node.text or "")
            for old, new in mapping.items():
                sheet = re.sub(r"#" + re.escape(old) + r"(?=[\s,.{]|$)", "#" + new, sheet)
            node.text = sheet
    cleaned = ET.tostring(root, encoding="utf-8")
    if len(cleaned) > limit:
        _error("source-too-large", "The normalized SVG exceeds the supported size limit.")
    return cleaned, width, height


def _check_references(root, ids, *, max_depth=MAX_DEPTH, max_expanded_nodes=MAX_EXPANDED_NODES):
    """Reject recursive definitions and exponential <use> expansion."""
    dependencies = {}
    for name, node in ids.items():
        targets = set()
        for item in node.iter():
            for value in item.attrib.values():
                if value.startswith("#") and item.get(f"{{{XLINK}}}href") == value:
                    targets.add(value[1:])
                targets.update(match[2].strip()[1:] for match in _URL.finditer(value))
        dependencies[name] = targets
    state, reference_depths = {}, {}

    def visit(name, depth=0):
        if depth > max_depth:
            _error("svg-complexity", "SVG resource references are nested too deeply.")
        if name not in ids:
            _error("invalid-svg", "The SVG refers to an unknown local resource.")
        if state.get(name) == 1:
            _error("svg-complexity", "Recursive SVG resources are not allowed.")
        if state.get(name) == 2:
            return reference_depths[name]
        state[name] = 1
        longest = 0
        for target in dependencies[name]:
            longest = max(longest, 1 + visit(target, depth + 1))
        # A previously visited target still contributes its full reference
        # chain. Otherwise definitions ordered leaf-first bypass the limit.
        if longest > max_depth:
            _error("svg-complexity", "SVG resource references are nested too deeply.")
        reference_depths[name] = longest
        state[name] = 2
        return longest

    for name in ids:
        visit(name)
    cache = {}

    def cost(node):
        key = id(node)
        if key in cache:
            return cache[key]
        total = 1
        if node.tag == f"{{{SVG}}}use":
            ref = node.get(f"{{{XLINK}}}href", "")
            if not ref.startswith("#") or ref[1:] not in ids:
                _error("invalid-svg", "SVG use elements need a valid local target.")
            total += cost(ids[ref[1:]])
        for child in node:
            total += cost(child)
            if total > max_expanded_nodes:
                _error("svg-complexity", "The SVG expands into too many drawing elements.")
        cache[key] = total
        return total

    cost(root)


def _palette(palette):
    if not isinstance(palette, dict) or any(not isinstance(palette.get(key), str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", palette[key]) for key in PALETTE_KEYS):
        _error("invalid-palette", "The icon palette needs six validated #RRGGBB theme colors.")
    return {key: palette[key].lower() for key in PALETTE_KEYS}


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 256:
        _error("invalid-name", "The application name must contain 1 to 256 characters.")
    name = " ".join("".join(char for char in unicodedata.normalize("NFKC", value) if not unicodedata.category(char).startswith("C")).split())
    if not name:
        _error("invalid-name", "The application name is empty.")
    # The desktop catalog permits 256 characters; the generated label remains
    # compact without making otherwise valid apps unavailable for all styles.
    return name[:160]


def _monogram(name):
    words = ["".join(char for char in word if unicodedata.category(char)[0] in "LN") for word in name.split()]
    words = [word for word in words if word]
    if not words:
        return "?"
    if unicodedata.east_asian_width(words[0][0]) in "WF":
        return words[0][0]
    return (words[0][0] + words[1][0] if len(words) > 1 else words[0][:2]).upper()


def _mix(a, b, amount):
    return "#" + "".join(f"{round(int(a[index:index + 2], 16) * (1 - amount) + int(b[index:index + 2], 16) * amount):02x}" for index in (1, 3, 5))


def _node(parent, tag, **attributes):
    return ET.SubElement(parent, f"{{{SVG}}}{tag}", {key.replace("_", "-"): str(value) for key, value in attributes.items()})


def render_icon(source: SourceIcon | None, name: str, palette: dict, style="badge", size=256, radius=16) -> bytes:
    """Return a self-contained 32–512px SVG. No original/output files are changed."""
    size, colors, name = _size(size), _palette(palette), _name(name)
    if style not in STYLES:
        _error("invalid-style", "Choose badge, engraved or monogram.")
    if isinstance(radius, bool) or not isinstance(radius, (float, int)) or not math.isfinite(radius) or not 4 <= radius <= 24:
        _error("invalid-radius", "Icon corner radius must be between 4 and 24 on the 64-unit grid.")
    if style != "monogram" and not isinstance(source, SourceIcon):
        _error("missing-source", "This style needs a readable application original; monogram is available without one.")
    root = ET.Element(f"{{{SVG}}}svg", {"width": str(size), "height": str(size), "viewBox": "0 0 64 64", "role": "img"})
    _node(root, "title").text = name + " · Marshmallow " + style
    curve = f"{radius:g}"
    _node(root, "rect", x=5, y=7, width=54, height=52, rx=curve, fill=colors["ink"], opacity="0.09")
    _node(root, "rect", x=5, y=5, width=54, height=52, rx=curve, fill=colors["card"], stroke=_mix(colors["card"], colors["berry"], .22), stroke_width="0.8")
    _node(root, "path", d="M17 8 H45", fill="none", stroke=colors["paper"], stroke_width="1.5", stroke_linecap="round", opacity="0.75")
    if style == "monogram":
        _node(root, "rect", x=12, y=12, width=40, height=38, rx=f"{max(4, radius - 4):g}", fill=colors["tint"])
        label = _monogram(name)
        _node(root, "text", x=32, y=40, text_anchor="middle", font_family="sans-serif", font_size="24" if len(label) == 1 else "21", font_weight="700", fill=colors["berry"]).text = label
    else:
        # Validate even caller-created SourceIcon objects; only sanitized bytes
        # ever reach an SVG consumer or the optional rasterizer.
        if source.kind == "svg":
            data, _, _ = _clean_svg(source.data)
            logo = ET.fromstring(data)
            left, top, width, height = map(float, re.split(r"[\s,]+", logo.get("viewBox").strip()))
            scale = min(40 / width, 40 / height)
            x, y = 12 + (40 - width * scale) / 2 - left * scale, 11 + (40 - height * scale) / 2 - top * scale
            if not all(math.isfinite(value) and abs(value) <= MAX_COORDINATE for value in (scale, x, y)):
                _error("source-dimensions", "The SVG viewport cannot be fitted within the supported coordinate bounds.")
            # QtSvg's SVG Tiny renderer skips nested <svg> viewports. Flatten
            # the root to a transformed group while keeping its drawing styles.
            logo.tag = f"{{{SVG}}}g"
            for attribute in ("x", "y", "width", "height", "viewBox", "preserveAspectRatio", "version", "baseProfile", "overflow"):
                logo.attrib.pop(attribute, None)
            fitted = ET.Element(f"{{{SVG}}}g", {"transform": f"translate({x:.8g} {y:.8g}) scale({scale:.8g})"})
            fitted.append(logo)
            # Flattening an SVG viewport must not let out-of-viewBox artwork
            # paint over the badge or its transparent corners. QtSvg 6.7+
            # supports bounded masks; clipPath is unsupported:
            # https://doc.qt.io/qt-6/svgextensions.html
            bounds = {"x": f"{12 + (40 - width * scale) / 2:.8g}",
                      "y": f"{11 + (40 - height * scale) / 2:.8g}",
                      "width": f"{width * scale:.8g}", "height": f"{height * scale:.8g}"}
            defs = _node(root, "defs")
            viewport = _node(defs, "mask", id="marshmallow-logo-viewport", maskUnits="userSpaceOnUse",
                             maskContentUnits="userSpaceOnUse", **bounds)
            _node(viewport, "rect", fill="#ffffff", **bounds)
            logo = ET.Element(f"{{{SVG}}}g", {"mask": "url(#marshmallow-logo-viewport)"})
            logo.append(fitted)
        elif source.kind == "png":
            data, _, _ = _clean_png(source.data)
            logo = ET.Element(f"{{{SVG}}}image", {"x": "12", "y": "11", "width": "40", "height": "40", "preserveAspectRatio": "xMidYMid meet", f"{{{XLINK}}}href": "data:image/png;base64," + base64.b64encode(data).decode("ascii")})
        else:
            _error("unsupported-format", "Use a validated SVG or PNG original.")
        if style == "engraved":
            defs = _node(root, "defs")
            effect = _node(defs, "filter", id="marshmallow-engraving", filterUnits="userSpaceOnUse",
                           x="12", y="11", width="40", height="40", color_interpolation_filters="sRGB")
            dark, light = colors["berry"], _mix(colors["card"], colors["berry"], .16)
            matrix = []
            for index in (1, 3, 5):
                start = int(dark[index:index + 2], 16) / 255
                span = int(light[index:index + 2], 16) / 255 - start
                matrix.extend([span * .2126, span * .7152, span * .0722, 0, start])
            matrix.extend([0, 0, 0, 1, 0])
            _node(effect, "feColorMatrix", type="matrix", values=" ".join(f"{value:.6g}" for value in matrix))
            group = _node(root, "g", filter="url(#marshmallow-engraving)")
            group.append(logo)
        else:
            root.append(logo)
    rendered = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if len(rendered) > MAX_RENDER_BYTES:
        _error("source-too-large", "The generated icon exceeds 4 MiB.")
    return rendered


_qt_application = None


def _clean_rendered_svg(content, *, allow_metadata=True):
    # An engraved badge adds at most 14 nodes and four nesting levels to the
    # already bounded source. Keep source budgets unchanged while accepting
    # valid renderer output right up to those limits.
    return _clean_svg(content, limit=MAX_RENDER_BYTES, max_nodes=MAX_NODES + 16,
                      max_depth=MAX_DEPTH + 4, max_expanded_nodes=MAX_EXPANDED_NODES + 16,
                      allow_metadata=allow_metadata)


def validate_rendered_svg(content: bytes) -> None:
    """Validate a cached generated icon without altering bytes or its token.

    Hashes establish integrity, not safe SVG content. Source-only metadata is
    rejected here because this caller retains the original bytes; sanitizing
    and then discarding a metadata subtree would leave it unchecked on disk.
    SVG generation removes that metadata before adding the badge, so normal
    generated icons and their identifiers are preserved exactly. The generated
    canvas contract also prevents an unfitted source's large intrinsic size
    from being handed directly to an image loader through the cache.
    """
    cleaned, _, _ = _clean_rendered_svg(content, allow_metadata=False)
    root = ET.fromstring(cleaned)
    width, height = _length(root.get("width")), _length(root.get("height"))
    viewbox = tuple(map(float, re.split(r"[\s,]+", root.get("viewBox").strip())))
    if width is None or height is None or width != height or not 32 <= width <= 512 or viewbox != (0, 0, 64, 64):
        _error("source-dimensions", "Generated icons must use a bounded square canvas and the 64-unit viewBox.")


def rasterize_svg(svg: bytes, *, size=256) -> bytes:
    """Optionally rasterize validated SVG bytes with PySide6/QtSvg, in memory."""
    global _qt_application
    size = _size(size)
    cleaned, _, _ = _clean_rendered_svg(svg)
    try:
        from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QRectF, qVersion
        from PySide6.QtGui import QGuiApplication, QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer
    except ImportError:
        _error("rasterizer-unavailable", "PNG export requires optional PySide6 with QtSvg; SVG output is available.")
    if tuple(int(value) for value in qVersion().split(".")[:2]) < (6, 7):
        _error("rasterizer-unavailable", "PNG export requires QtSvg 6.7 or later.")
    if QGuiApplication.instance() is None:
        previous = os.environ.get("QT_QPA_PLATFORM")
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        try:
            _qt_application = QGuiApplication([])
        finally:
            if previous is None:
                os.environ.pop("QT_QPA_PLATFORM", None)
            else:
                os.environ["QT_QPA_PLATFORM"] = previous
    renderer = QSvgRenderer(QByteArray(cleaned))
    if not renderer.isValid():
        _error("rasterization-failed", "QtSvg could not render this icon.")
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size, size))
    finally:
        painter.end()
    output = QByteArray()
    buffer = QBuffer(output)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "PNG"):
        _error("rasterization-failed", "The rendered icon could not be encoded as PNG.")
    return bytes(output)
