"""Window-local, bounded LRU of image previews and their derived channels."""
from collections import OrderedDict
from copy import deepcopy
from threading import Lock

from .files_preview import PreviewPathChanged, check_preview_cancel, preview_kind, verified_file

MAX_ENTRIES = 12
MAX_BYTES = 8 * 1024 * 1024
PREFIX = 'data:image/png;base64,'


def _encoded(source):
    return isinstance(source, str) and source.isascii() and source.startswith(PREFIX)


class PreviewCache:
    """Cache encoded payloads on one worker; the GUI thread can close it."""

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

    def _verify_current(self, key):
        try:
            with verified_file(*key):
                pass
        except (OSError, ValueError, RuntimeError):
            with self._lock:
                if key in self._items:
                    self._drop(key)
            raise

    def close(self):
        with self._lock:
            self._closed = True
            self._items.clear()
            self._bytes = 0

    def load(self, path, expected, decoder, *, publish=None, cancelled=None):
        check_preview_cancel(cancelled)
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
            # Recheck identity and read access, without reading content.
            self._verify_current(key)
            check_preview_cancel(cancelled)
            with self._lock:
                if key in self._items:
                    self._items.move_to_end(key)
            return deepcopy(hit[0])

        def verify_progressive():
            try:
                self._verify_current(key)
            except (OSError, ValueError, RuntimeError) as error:
                if isinstance(error, PreviewPathChanged):
                    raise
                # A readable fast snapshot must not survive a lost path/access
                # during refinement. Keep legacy cache-hit OSError semantics.
                raise PreviewPathChanged('file unavailable') from error

        if publish is not None:
            def checked_publish(result):
                check_preview_cancel(cancelled)
                verify_progressive()
                check_preview_cancel(cancelled)
                publish(result)
            kwargs['publish'] = checked_publish
        try:
            result = decoder(path, expected, **kwargs)
        except (OSError, ValueError, RuntimeError):
            check_preview_cancel(cancelled)
            if publish is not None:
                verify_progressive()
            else:
                self._verify_current(key)
            raise
        check_preview_cancel(cancelled)
        if publish is not None:
            verify_progressive()
        else:
            self._verify_current(key)
        source = result.get('source', '')
        if result.get('kind') == 'image' and _encoded(source) and len(source) <= self._max_bytes:
            with self._lock:
                if not self._closed and self._max_entries:
                    check_preview_cancel(cancelled)
                    while self._items and (len(self._items) >= self._max_entries
                                           or self._bytes + len(source) > self._max_bytes):
                        self._drop(next(iter(self._items)))
                    self._items[key] = (deepcopy(result), OrderedDict())
                    self._bytes += len(source)
        return result

    def load_channel(self, path, expected, source, mode, decoder, *, cancelled=None):
        if mode not in ('rgba', 'r', 'g', 'b', 'a'):
            raise ValueError('invalid channel')
        check_preview_cancel(cancelled)
        key = (path, expected)
        self._verify_current(key)
        check_preview_cancel(cancelled)
        if mode == 'rgba':
            return ''
        with self._lock:
            entry = self._items.get(key)
            if entry is not None and entry[0]['source'] == source:
                self._items.move_to_end(key)
                if mode in entry[1]:
                    entry[1].move_to_end(mode)
                    return entry[1][mode]
        try:
            result = decoder(source, mode)
        except (OSError, ValueError, RuntimeError):
            check_preview_cancel(cancelled)
            self._verify_current(key)
            raise
        check_preview_cancel(cancelled)
        self._verify_current(key)
        check_preview_cancel(cancelled)
        if not _encoded(result):
            return result
        with self._lock:
            entry = self._items.get(key)
            if (entry is None or entry[0]['source'] != source or self._closed
                    or len(source) + len(result) > self._max_bytes):
                return result
            check_preview_cancel(cancelled)
            self._items.move_to_end(key)
            # Keep the base image and evict its least recently used channel
            # if the group's own payload cannot fit the new result.
            channels = entry[1]
            while len(source) + sum(map(len, channels.values())) + len(result) > self._max_bytes:
                _, discarded = channels.popitem(last=False)
                self._bytes -= len(discarded)
            while self._bytes + len(result) > self._max_bytes:
                self._drop(next(iter(self._items)))
            entry[1][mode] = result
            self._bytes += len(result)
        return result
