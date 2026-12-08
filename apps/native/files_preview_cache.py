"""Window-local, bounded LRU of final image previews and their derived channels."""
from collections import OrderedDict
from copy import deepcopy
from threading import Lock

from .files_preview import preview_kind, verified_file, verify_path_identity

MAX_ENTRIES = 12
MAX_BYTES = 8 * 1024 * 1024
PREFIX = 'data:image/png;base64,'


def _encoded(source):
    return isinstance(source, str) and source.isascii() and source.startswith(PREFIX)


def _check_cancel(cancelled):
    if cancelled is not None and cancelled():
        raise ValueError('preview cancelled')


class PreviewCache:
    """One worker uses the cache; close() can run on the GUI thread.

    The budget counts ASCII encoded payload characters, not process RSS.
    No input raster, temporary fast image or text is retained here.
    """

    def __init__(self, max_entries=MAX_ENTRIES, max_bytes=MAX_BYTES):
        self._items = OrderedDict()
        self._bytes = 0
        self._max_entries = max(0, max_entries)
        self._max_bytes = max(0, max_bytes)
        self._lock = Lock()
        self._closed = False

    def _drop(self, key):
        image, channels = self._items.pop(key)
        self._bytes -= len(image['source']) + sum(map(len, channels.values()))

    def close(self):
        with self._lock:
            self._closed = True
            self._items.clear()
            self._bytes = 0

    def load(self, path, expected, decoder, *, publish=None, cancelled=None):
        _check_cancel(cancelled)
        kwargs = {}
        if cancelled is not None:
            kwargs['cancelled'] = cancelled
        if preview_kind(path) not in ('image', 'blend'):
            return decoder(path, expected, **kwargs)
        key = (path, expected)
        with self._lock:
            for old in list(self._items):
                if old[0] == path and old != key:
                    self._drop(old)
            hit = self._items.get(key)
        if hit is not None:
            try:
                # Recheck identity and read access, without reading content.
                with verified_file(path, expected):
                    pass
            except (OSError, ValueError, RuntimeError):
                with self._lock:
                    if key in self._items:
                        self._drop(key)
                raise
            _check_cancel(cancelled)
            with self._lock:
                if key in self._items:
                    self._items.move_to_end(key)
            return deepcopy(hit[0])

        if publish is not None:
            def checked_publish(result):
                _check_cancel(cancelled)
                verify_path_identity(path, expected)
                publish(result)
            kwargs['publish'] = checked_publish
        try:
            result = decoder(path, expected, **kwargs)
        except (OSError, ValueError, RuntimeError):
            # A refinement failure must not disguise a path replacement.
            _check_cancel(cancelled)
            verify_path_identity(path, expected)
            raise
        _check_cancel(cancelled)
        verify_path_identity(path, expected)
        source = result.get('source', '')
        if result.get('kind') == 'image' and _encoded(source) and len(source) <= self._max_bytes:
            with self._lock:
                if not self._closed and self._max_entries:
                    _check_cancel(cancelled)
                    while self._items and (len(self._items) >= self._max_entries
                                           or self._bytes + len(source) > self._max_bytes):
                        self._drop(next(iter(self._items)))
                    self._items[key] = (deepcopy(result), {})
                    self._bytes += len(source)
        return result

    def load_channel(self, path, expected, source, mode, decoder, *, cancelled=None):
        if mode not in ('r', 'g', 'b', 'a'):
            raise ValueError('invalid channel')
        _check_cancel(cancelled)
        key = (path, expected)
        with self._lock:
            entry = self._items.get(key)
            if entry is not None and entry[0]['source'] == source:
                self._items.move_to_end(key)
                if mode in entry[1]:
                    return entry[1][mode]
        result = decoder(source, mode)
        _check_cancel(cancelled)
        if not _encoded(result):
            return result
        with self._lock:
            entry = self._items.get(key)
            if (entry is None or entry[0]['source'] != source or self._closed
                    or len(source) + sum(map(len, entry[1].values())) + len(result) > self._max_bytes):
                return result
            _check_cancel(cancelled)
            self._items.move_to_end(key)
            while self._bytes + len(result) > self._max_bytes:
                self._drop(next(iter(self._items)))
            entry[1][mode] = result
            self._bytes += len(result)
        return result
