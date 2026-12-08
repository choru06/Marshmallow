"""Bounded viewport requests; one job in flight, no executor backlog."""
MAX_VISIBLE = 48
MAX_SOURCE = 96 * 1024


class ThumbnailWindow:
    def __init__(self):
        self.generation = 0
        self.pending = None
        self.visible = {}
        self._by_path = {}

    def reset(self):
        self.generation += 1
        self.visible.clear()
        self._by_path.clear()

    def retain_current(self, identities):
        """Keep viewport entries only while their scanned identities match."""
        def current(key):
            return identities.get(key[0]) == key[1]

        # Retire an obsolete pending result even if its key later reappears.
        # Keep the occupied slot until the worker actually finishes.
        if self.pending is not None and not current(self.pending[1]):
            self.generation += 1
        desired = {key: value for key, value in self.visible.items() if current(key)}
        if len(desired) == len(self.visible):
            return False
        self._replace_visible(desired)
        return True

    def set_visible(self, keys):
        desired = {}
        for key in keys:
            if len(desired) >= MAX_VISIBLE:
                break
            desired[key] = self.visible.get(key)
        # A job that leaves the viewport is retired even if the same key
        # returns before the worker finishes. Keep its occupied slot until then.
        if self.pending is not None and self.pending[1] not in desired:
            self.generation += 1
        if list(desired) == list(self.visible):
            return False
        self._replace_visible(desired)
        return True

    def _replace_visible(self, desired):
        self.visible = desired
        self._by_path = {}
        # Preserve the first key if a caller supplies two identities for
        # the same path. Store keys only; encoded sources stay in visible.
        for key in desired:
            self._by_path.setdefault(key[0], key)

    def next_job(self):
        if self.pending is not None:
            return None
        for key, value in self.visible.items():
            if value is None:
                self.pending = (self.generation, key)
                return self.pending
        return None

    def finish(self, job, source):
        if job != self.pending:
            return False
        self.pending = None
        generation, key = job
        if generation != self.generation or key not in self.visible:
            return False
        # Empty means attempted and failed: no retry storm on malformed input.
        self.visible[key] = (source if isinstance(source, str) and source.isascii()
                             and source.startswith('data:image/png;base64,')
                             and len(source) <= MAX_SOURCE else '')
        return True

    def source(self, path):
        return self.visible.get(self._by_path.get(path)) or ''
