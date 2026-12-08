"""Window-local, worker-owned LRU of encoded image previews; no disk writes."""
from collections import OrderedDict

from .files_preview import preview_kind, verified_file, verify_path_identity

MAX_ENTRIES = 12
MAX_BYTES = 8 * 1024 * 1024


class PreviewCache:
    def __init__(self, max_entries=MAX_ENTRIES, max_bytes=MAX_BYTES):
        self._items = OrderedDict()
        self._bytes = 0
        self._max_entries = max_entries
        self._max_bytes = max_bytes

    def _drop(self, key):
        self._bytes -= len(self._items.pop(key)['source'])

    def load(self, path, expected, decoder):
        if preview_kind(path) not in ('image', 'blend'):
            return decoder(path, expected)
        key = (path, expected)
        for old in list(self._items):
            if old[0] == path and old != key:
                self._drop(old)
        if key in self._items:
            try:
                # Reopen for read access and reject stale/replaced files even
                # on cache hits; do not read or decode image bytes again.
                with verified_file(path, expected):
                    pass
            except (OSError, ValueError, RuntimeError):
                self._drop(key)
                raise
            self._items.move_to_end(key)
            return dict(self._items[key])
        result = decoder(path, expected)
        # Raster conversion may finish after the bounded file read. Do not
        # publish or retain a decoded image for a replaced path.
        verify_path_identity(path, expected)
        source = result.get('source', '')
        if (result.get('kind') == 'image' and isinstance(source, str) and source.isascii()
                and source.startswith('data:image/png;base64,') and len(source) <= self._max_bytes):
            while self._items and (len(self._items) >= self._max_entries
                                   or self._bytes + len(source) > self._max_bytes):
                self._drop(next(iter(self._items)))
            if self._max_entries > 0:
                self._items[key] = dict(result)
                self._bytes += len(source)
        return result
