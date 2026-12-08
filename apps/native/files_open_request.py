"""One-use document dispatch for the exact visible browser snapshot."""
from dataclasses import dataclass


@dataclass(frozen=True)
class OpenRequest:
    path: str
    identity: tuple
    tab: object
    snapshot: dict
    filters: tuple


def _filters(tab):
    return tab.query, tab.hidden, tab.category


class OpenDispatch:
    def __init__(self):
        self._pending = None

    def begin(self, tab, path, identity):
        self._pending = OpenRequest(path, identity, tab, tab.snapshot, _filters(tab))

    def cancel(self):
        self._pending = None

    def consume(self, tab, rows):
        request, self._pending = self._pending, None
        if (request is None or request.tab is not tab or request.snapshot is not tab.snapshot
                or request.filters != _filters(tab)
                or not any(row["path"] == request.path and row.get("canOpen") is True for row in rows)):
            return None
        return request
