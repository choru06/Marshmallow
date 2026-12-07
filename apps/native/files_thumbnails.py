"""Bounded viewport scheduler; only the GUI thread owns this state."""
from itertools import islice

MAX_VISIBLE = 48
MAX_SOURCE = 100 * 1024
THUMB_EDGE = 128


class ThumbnailViewport:
    def __init__(self):
        self.generation = 0
        self.visible = ()
        self.results = {}
        self.pending = None
        self.paused = False

    def pause(self):
        self.paused = True

    def reset(self):
        self.generation += 1
        self.visible = ()
        self.results.clear()
        # Keep pending until the worker returns; never enqueue behind it.

    def set_visible(self, keys):
        keys = tuple(dict.fromkeys(islice(keys, MAX_VISIBLE)))
        resumed, self.paused = self.paused, False
        if keys == self.visible:
            return resumed
        self.visible = keys
        self.results = {key: self.results[key] for key in keys if key in self.results}
        return True

    def source(self, path):
        return next((self.results.get(key, '') for key in self.visible if key[0] == path), '')

    def take(self):
        if self.paused or self.pending is not None:
            return None
        for key in self.visible:
            if key not in self.results:
                self.pending = (self.generation, key)
                return self.pending
        return None

    def complete(self, job, source):
        if job != self.pending or job is None:
            return False
        self.pending = None
        generation, key = job
        if generation != self.generation or key not in self.visible:
            return False
        if not (isinstance(source, str) and len(source) <= MAX_SOURCE and source.isascii()
                and source.startswith('data:image/png;base64,')):
            source = ''
        self.results[key] = source
        return True
