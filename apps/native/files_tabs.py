"""Bounded, session-only navigation state for the native file browser."""
from dataclasses import dataclass, field
from pathlib import Path

from .files import filter_rows, index_names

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
    _cache_rows: list | None = field(default=None, init=False, repr=False, compare=False)
    _ordered_rows: dict = field(default_factory=dict, init=False, repr=False, compare=False)
    _name_keys: dict | None = field(default=None, init=False, repr=False, compare=False)

    @property
    def path(self):
        return self.snapshot['path']

    def visible_rows(self, order):
        rows = self.snapshot['rows']
        # File operations may replace the snapshot mapping while retaining
        # read-only rows. Only a new row list invalidates the view caches.
        if rows is not self._cache_rows:
            self._ordered_rows.clear()
            self._name_keys = None
            self._cache_rows = rows
        if order != 'name':
            # Sorting is independent of the search and hidden-file filter.
            # Cache only the two supported non-name orders for this snapshot.
            if order not in self._ordered_rows:
                self._ordered_rows[order] = filter_rows(rows, '', True, order)
            rows = self._ordered_rows[order]
        # Build only on the first nonempty search, not on ordinary navigation.
        if self.query and self._name_keys is None:
            self._name_keys = index_names(self.snapshot['rows'])
        # Name mode filters without reordering the supplied rows.
        return filter_rows(rows, self.query, self.hidden, 'name', name_keys=self._name_keys)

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
        # A refresh can change read/write identities without changing any
        # displayed field (e.g. replacement with the same size and mtime).
        # Reuse only equal immutable rows, never the old approval mapping.
        old_rows = self.snapshot['rows']
        if (action == 'refresh' and previous == snapshot['path']
                and self._cache_rows is old_rows and old_rows == snapshot['rows']):
            self.snapshot = dict(snapshot, rows=old_rows)
        else:
            self.snapshot = snapshot
            self._cache_rows = None
            self._ordered_rows.clear()
            self._name_keys = None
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
        self.tabs.append(BrowserTab(snapshot=self.active.snapshot))
        self.index = len(self.tabs) - 1
        return True

    def close_current(self):
        if len(self.tabs) == 1:
            return False
        self.tabs.pop(self.index)
        self.index = min(self.index, len(self.tabs) - 1)
        return True
