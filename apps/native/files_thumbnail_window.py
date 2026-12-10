"""Bounded viewport requests; one job in flight, no executor backlog."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

MAX_VISIBLE = 48
MAX_SOURCE = 96 * 1024


class ThumbnailWindow:
    def __init__(self):
        self.generation = 0
        self.pending = None
        self.pending_cancel = None
        self.visible = {}
        self._by_path = {}

    def _retire(self):
        self.generation += 1
        if self.pending_cancel is not None:
            self.pending_cancel.set()

    def reset(self):
        self._retire()
        self.visible.clear()
        self._by_path.clear()

    def retain_current(self, identities):
        """Keep viewport entries only while their scanned identities match."""
        def current(key):
            return identities.get(key[0]) == key[1]

        # Retire an obsolete pending result even if its key later reappears.
        # Keep the occupied slot until the worker actually finishes.
        if self.pending is not None and not current(self.pending[1]):
            self._retire()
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
            self._retire()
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
                # The worker receives only this job-local Event, never the
                # mutable viewport or a reference to the GUI host.
                self.pending_cancel = Event()
                return self.pending
        return None

    def abort_submission(self, job):
        """Release a reservation which never obtained a future."""
        if self.pending is None or job != self.pending:
            return False
        self._retire()
        self.pending = None
        self.pending_cancel = None
        return True

    def finish(self, job, source, *, verify=None):
        if self.pending is None or job != self.pending:
            return False
        self.pending = None
        self.pending_cancel = None
        generation, key = job
        if generation != self.generation or key not in self.visible:
            return False
        # Empty means attempted and failed: no retry storm on malformed input.
        source = (source if isinstance(source, str) and source.isascii()
                  and source.startswith('data:image/png;base64,')
                  and len(source) <= MAX_SOURCE else '')
        # A worker may finish just before the file is replaced. Recheck only
        # a live, usable result, without reopening or decoding the file.
        if source and verify is not None:
            try:
                verify(*key)
            except (OSError, ValueError, RuntimeError):
                source = ''
        self.visible[key] = source
        return True

    def source(self, path):
        return self.visible.get(self._by_path.get(path)) or ''


def submit_thumbnail(window, pool, load, decoder):
    """Reserve one viewport job and return its owning pool, job and future."""
    job = window.next_job()
    if job is None:
        return pool, None, None
    path, expected = job[1]
    try:
        future = pool.submit(load, path, expected, decoder,
                             cancelled=window.pending_cancel.is_set)
    except (OSError, RuntimeError):
        # submit() may have queued the job before thread startup failed.
        # Cancel and replace the single-job pool, not just its viewport slot.
        window.abort_submission(job)
        pool.shutdown(wait=False, cancel_futures=True)
        # A later viewport request can retry; do not immediately pump again
        # or mark a valid image permanently failed due to worker exhaustion.
        return ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-thumbnail'), None, None
    return pool, job, future
