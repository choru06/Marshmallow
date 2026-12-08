"""One-use trash approvals for the active store and tab snapshot."""
from dataclasses import dataclass
from uuid import uuid4


@dataclass(frozen=True)
class _Request:
    token: str
    action: str
    source: str
    store: object
    tab: object
    snapshot: dict
    payload: object


class TrashApproval:
    def __init__(self):
        self._pending = None

    def clear(self):
        self._pending = None

    def prepare(self, store, tab, action, source, payload):
        token = uuid4().hex
        self._pending = _Request(token, action, source, store, tab, tab.snapshot, payload)
        return token

    def consume(self, store, tab, token, action, source):
        request, self._pending = self._pending, None
        if (request is None or request.store is not store or request.tab is not tab
                or request.snapshot is not tab.snapshot
                or (request.token, request.action, request.source) != (token, action, source)):
            return None
        return request.payload
