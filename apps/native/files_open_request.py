"""One-use document dispatch tied to the exact visible browser snapshot."""
from dataclasses import dataclass


@dataclass(frozen=True)
class OpenRequest:
    path: str
    tab: object
    snapshot: dict
    query: str
    hidden: bool


class OpenDispatch:
    def __init__(self):
        self._pending = None

    def begin(self, tab, path):
        self._pending = OpenRequest(path, tab, tab.snapshot, tab.query, tab.hidden)

    def cancel(self):
        self._pending = None

    def consume(self, tab, rows):
        request, self._pending = self._pending, None
        if (request is None or request.tab is not tab or request.snapshot is not tab.snapshot
                or (request.query, request.hidden) != (tab.query, tab.hidden)
                or not any(row['path'] == request.path and row.get('canOpen') is True for row in rows)):
            return ''
        return request.path
