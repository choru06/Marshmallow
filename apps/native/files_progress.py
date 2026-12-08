"""Thread-safe byte progress for a single cancellable file transfer."""
from threading import Lock


class CopyProgress:
    def __init__(self, total=None):
        if total is not None and (type(total) is not int or total < 0):
            raise ValueError('invalid byte count')
        self._total = total
        self._done = 0
        self._lock = Lock()

    def _update(self, done):
        if type(done) is not int or self._total is None or not self._done <= done <= self._total:
            raise ValueError('invalid progress')
        self._done = done

    def update(self, done):
        with self._lock:
            self._update(done)

    def report(self, done, total):
        with self._lock:
            if type(total) is not int or total < 0 or (self._total is not None and self._total != total):
                raise ValueError('invalid total')
            if type(done) is not int or not self._done <= done <= total:
                raise ValueError('invalid progress')
            self._total = total
            self._done = done

    @property
    def total(self):
        with self._lock:
            return self._total

    @property
    def percent(self):
        with self._lock:
            # 100% is reserved for a successfully published file. An unknown
            # total represents planning; empty files still need publication.
            if self._total is None:
                return -1
            return min(99, self._done * 100 // self._total) if self._total else 0
