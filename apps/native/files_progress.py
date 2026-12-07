"""Thread-safe byte progress for a single cancellable file transfer."""
from threading import Lock


class CopyProgress:
    def __init__(self, total):
        if type(total) is not int or total < 0:
            raise ValueError('invalid byte count')
        self.total = total
        self._done = 0
        self._lock = Lock()

    def update(self, done):
        with self._lock:
            if not self._done <= done <= self.total:
                raise ValueError('invalid progress')
            self._done = done

    @property
    def percent(self):
        with self._lock:
            # 100% is reserved for a successfully published file. Empty files
            # also have a publication/sync phase and must not divide by zero.
            return min(99, self._done * 100 // self.total) if self.total else 0
