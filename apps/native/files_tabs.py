"""Bounded, session-only navigation state for the native file browser."""
from dataclasses import dataclass, field
from pathlib import Path

from . import files
from .files import filter_rows, index_names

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
    category: str = 'all'
    refresh_error: str = ''
    _cache_rows: list | None = field(default=None, init=False, repr=False, compare=False)
    _ordered_rows: dict = field(default_factory=dict, init=False, repr=False, compare=False)
    _name_keys: dict | None = field(default=None, init=False, repr=False, compare=False)
    _initial_keys: dict | None = field(default=None, init=False, repr=False, compare=False)
    _last_view: tuple | None = field(default=None, init=False, repr=False, compare=False)
    _last_matches: tuple = field(default=(), init=False, repr=False, compare=False)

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
            self._initial_keys = None
            self._last_view = None
            self._last_matches = ()
            self._cache_rows = rows
        if order != 'name':
            # Sorting is independent of the search and hidden-file filter.
            # Cache only the five supported alternate orders for this snapshot.
            if order not in self._ordered_rows:
                self._ordered_rows[order] = filter_rows(
                    rows, '', True, order, name_ordered=self.snapshot.get('nameOrdered', False))
            rows = self._ordered_rows[order]
        # Build only on the first nonempty search, not on ordinary navigation.
        terms = files.search_terms(self.query)
        if terms and self._name_keys is None:
            self._name_keys = index_names(self.snapshot['rows'])
        initials = files.initial_terms(self.query, terms)
        has_initials = bool(initials)
        if has_initials and self._initial_keys is None:
            # A mixed search can reject most names by its literal terms.
            # Keep the existing eager path for an initial-only first query.
            self._initial_keys = files.index_initials(self._name_keys, eager=len(initials) == len(terms))
        elif has_initials and len(initials) == len(terms) and isinstance(self._initial_keys, files._LazyInitialIndex):
            self._initial_keys = self._initial_keys.complete()
        # Entering/leaving initial mode can widen results without changing
        # the normalized terms (e.g. removing quotes around ㄱㅅ).
        view = (order, self.hidden, self.category, terms, has_initials)
        previous = self._last_view
        if previous == view:
            return list(self._last_matches)
        if (terms and previous is not None and previous[:3] == view[:3]
                and previous[4] == has_initials
                and files.search_refines(previous[3], terms)):
            result = filter_rows(self._last_matches, self.query, True, 'name',
                                 name_keys=self._name_keys, _terms=terms, initial_keys=self._initial_keys)
        else:
            result = filter_rows(rows, self.query, self.hidden, 'name', name_keys=self._name_keys,
                                 category=self.category, _terms=terms, initial_keys=self._initial_keys)
        # One view per tab, including ordinary browsing without a query.
        # Never cache write/approval identities;
        # return a separate list so callers cannot mutate our candidate set.
        self._last_view = view
        self._last_matches = tuple(result)
        return result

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
            self._initial_keys = None
            self._last_view = None
            self._last_matches = ()
        self.error = ''
        self.refresh_error = ''
        return previous != self.path


@dataclass(frozen=True)
class ClosedTab:
    # Preserve navigation only; rows and approval identities require a fresh scan.
    index: int
    path: str
    back: tuple
    forward: tuple
    query: str
    hidden: bool
    grid: bool
    category: str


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

    def move_current(self, delta):
        if type(delta) is not int or delta not in (-1, 1):
            return False
        target = self.index + delta
        if not 0 <= target < len(self.tabs):
            return False
        self.tabs.insert(target, self.tabs.pop(self.index))
        self.index = target
        return True

    @property
    def reopen_path(self):
        if not self._closed_tabs or len(self.tabs) >= MAX_TABS:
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
        self.tabs.insert(self.index, BrowserTab(
            snapshot=snapshot, back=list(closed.back), forward=list(closed.forward),
            query=closed.query, hidden=closed.hidden, grid=closed.grid, category=closed.category))
        return True

    def close_current(self):
        if len(self.tabs) == 1:
            return False
        tab = self.tabs.pop(self.index)
        if tab.path:
            self._closed_tabs.append(ClosedTab(
                self.index, tab.path, tuple(tab.back[-MAX_HISTORY:]), tuple(tab.forward[-MAX_HISTORY:]),
                tab.query, tab.hidden, tab.grid, tab.category))
            self._closed_tabs = self._closed_tabs[-MAX_CLOSED_TABS:]
        self.index = min(self.index, len(self.tabs) - 1)
        return True


class RefreshQueue:
    """One coalesced dirty bit and a generation for the active tab."""
    def __init__(self):
        self.path = ''
        self.generation = 0
        self.pending = False
        self.blocked = False

    def reset(self, path, *, catch_up=False):
        self.generation += 1
        self.path = path
        self.pending = bool(path and catch_up)

    def invalidate(self, *, requeue=False):
        self.generation += 1
        self.pending = bool(self.path and (self.pending or requeue))

    def set_blocked(self, blocked, *, in_flight=False):
        if blocked == self.blocked:
            return
        self.blocked = blocked
        if blocked:
            self.invalidate(requeue=in_flight)

    def request(self, path):
        if not path or path != self.path:
            return False
        # An event during a scan makes its result potentially stale. Coalesce
        # further events until the next scan takes the dirty bit.
        if not self.pending:
            self.generation += 1
        self.pending = True
        return True

    def take(self):
        if self.blocked or not self.pending:
            return None
        self.pending = False
        return (self.generation, self.path)

    def current(self, token):
        return bool(not self.blocked and self.path and token == (self.generation, self.path))


def retains_selection(before, after, path):
    if not path or before['path'] != after['path']:
        return False
    identity = before.get('selectionIdentities', {}).get(path)
    return identity is not None and identity == after.get('selectionIdentities', {}).get(path)


def watch_needs_reset(before, after, watched):
    """A pathname can still be listed by the watcher for a retired inode."""
    path = after['path']
    return bool(path and (path not in watched or before['path'] != path
                         or before.get('directoryIdentity') != after.get('directoryIdentity')))
