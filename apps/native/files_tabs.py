"""Bounded, session-only navigation state for the native file browser."""
from dataclasses import dataclass, field
from pathlib import Path
from .files import FileViewIndex

MAX_TABS = 8
MAX_HISTORY = 100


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
    _view: FileViewIndex = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        self._view = FileViewIndex(self.snapshot['rows'])

    def visible_rows(self, order):
        return self._view.visible(self.query, self.hidden, order)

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
        self._view = FileViewIndex(snapshot['rows'])
        self.error = ''
        return previous != self.path


class BrowserTabs:
    def __init__(self):
        self.tabs = [BrowserTab()]
        self.index = 0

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
        new_tab = BrowserTab(snapshot=self.active.snapshot)
        new_tab._view = self.active._view
        self.tabs.append(new_tab)
        self.index = len(self.tabs) - 1
        return True

    def close_current(self):
        if len(self.tabs) == 1:
            return False
        self.tabs.pop(self.index)
        self.index = min(self.index, len(self.tabs) - 1)
        return True
