"""Bounded, session-only navigation state for the native file browser."""
from dataclasses import dataclass, field
from pathlib import Path

MAX_TABS = 8
MAX_HISTORY = 100
MAX_CLOSED_TABS = MAX_TABS


def empty_snapshot():
    return {'path': '', 'parent': '', 'rows': [], 'skipped': 0, 'limited': False}


@dataclass
class BrowserTab:
    # Directory snapshots are replaced, never mutated. New tabs may share
    # the current snapshot until one of them independently navigates.
    snapshot: dict = field(default_factory=empty_snapshot)
    back: list = field(default_factory=list)
    forward: list = field(default_factory=list)
    query: str = ''
    hidden: bool = False
    grid: bool = False
    error: str = ''

    @property
    def path(self):
        return self.snapshot['path']

    def commit(self, snapshot, action):
        previous = self.path
        if action == 'back':
            self.back.pop()
            self.forward.append(previous)
        elif action == 'forward':
            self.forward.pop()
            self.back.append(previous)
        elif previous and previous != snapshot['path'] and action != 'refresh':
            self.back.append(previous)
            self.forward.clear()
        self.back = self.back[-MAX_HISTORY:]
        self.forward = self.forward[-MAX_HISTORY:]
        self.snapshot = snapshot
        self.error = ''
        return previous != self.path


@dataclass(frozen=True)
class ClosedTab:
    # Keep navigation metadata only; a closed tab must not retain rows or
    # file identities. Reopening always requires a fresh directory scan.
    index: int
    path: str
    back: tuple
    forward: tuple
    query: str
    hidden: bool
    grid: bool


class BrowserTabs:
    def __init__(self):
        self.tabs = [BrowserTab()]
        self.index = 0
        self._closed_tabs = []

    @property
    def active(self):
        return self.tabs[self.index]

    def labels(self):
        return [{'path': tab.path, 'name': Path(tab.path).name or tab.path or '홈'}
                for tab in self.tabs]

    def select(self, index):
        if type(index) is not int or not 0 <= index < len(self.tabs) or index == self.index:
            return False
        self.index = index
        return True

    def new(self):
        if len(self.tabs) >= MAX_TABS or not self.active.path:
            return False
        self.tabs.append(BrowserTab(snapshot=self.active.snapshot))
        self.index = len(self.tabs) - 1
        return True

    def close_current(self):
        if len(self.tabs) == 1:
            return False
        tab = self.tabs.pop(self.index)
        if tab.path:
            self._closed_tabs.append(ClosedTab(self.index, tab.path, tuple(tab.back),
                                               tuple(tab.forward), tab.query, tab.hidden, tab.grid))
            self._closed_tabs = self._closed_tabs[-MAX_CLOSED_TABS:]
        self.index = min(self.index, len(self.tabs) - 1)
        return True

    @property
    def reopen_path(self):
        if len(self.tabs) >= MAX_TABS or not self._closed_tabs:
            return ''
        return self._closed_tabs[-1].path

    def discard_closed(self):
        if not self._closed_tabs:
            return False
        self._closed_tabs.pop()
        return True

    def reopen(self, snapshot):
        path = self.reopen_path
        if not path or snapshot['path'] != path:
            return False
        closed = self._closed_tabs.pop()
        self.index = min(closed.index, len(self.tabs))
        self.tabs.insert(self.index, BrowserTab(snapshot=snapshot, back=list(closed.back),
                                              forward=list(closed.forward), query=closed.query,
                                              hidden=closed.hidden, grid=closed.grid))
        return True
