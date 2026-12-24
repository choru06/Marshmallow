"""Bounded selection and immutable copy plans from visible file rows."""
import errno
from dataclasses import dataclass
from typing import Optional

from .files_batch_copy import BatchItem, BatchResult, MAX_BATCH


@dataclass(frozen=True)
class SourceItem:
    path: str
    expected: Optional[tuple]
    entry: tuple


@dataclass(frozen=True)
class CopyPlan:
    kind: str
    items: tuple
    parent_id: tuple
    total: Optional[int]


def remaining_batch_plan(plan, result):
    """Offer only the untouched tail of a known interruption, never a retry."""
    if (not isinstance(plan, CopyPlan) or plan.kind != 'batch'
            or not isinstance(result, BatchResult) or not result.unattempted
            or not isinstance(result.completed, tuple) or not isinstance(result.unattempted, tuple)):
        return None
    if result.status == 'collision':
        if result.stopped is None or result.error_number not in (None, errno.EEXIST):
            return None
    elif result.status != 'cancelled' or result.error_number is not None:
        # Even a recognizable storage error may follow publication.
        return None

    stopped = () if result.stopped is None else (result.stopped,)
    expected = tuple(BatchItem(item.path, item.expected) for item in plan.items)
    if result.completed + stopped + result.unattempted != expected:
        return None
    # Use only the original approved identities and order. Keeping even a
    # one-file suffix in the batch path prevents leaving a pasteable source.
    items = plan.items[len(result.completed) + len(stopped):]
    return CopyPlan('batch', items, plan.parent_id, sum(item.expected[2] for item in items))


def _allowed_rows(snapshot, rows, selected=None):
    allowed = {}
    if not snapshot.get('directoryIdentity'):
        return allowed
    entries = snapshot.get('mutationIdentities', {})
    files = snapshot.get('identities', {})
    for row in rows:
        path = row['path']
        if selected is not None and path not in selected:
            continue
        kind = row['kind']
        if path in entries and (kind == 'directory' or (kind == 'file' and path in files)):
            allowed[path] = kind
    return allowed


class CopySelection:
    def __init__(self, snapshot, rows):
        self.paths = ()
        self.allowed = _allowed_rows(snapshot, rows)

    def toggle(self, path):
        if path not in self.allowed:
            return False
        if path in self.paths:
            self.paths = tuple(p for p in self.paths if p != path)
            return True
        if len(self.paths) >= MAX_BATCH or (self.paths and (
                self.allowed[path] == 'directory' or self.allowed[self.paths[0]] == 'directory')):
            return False
        self.paths += (path,)
        return True

    def select_all_files(self, eligible=None):
        paths = []
        for path, kind in self.allowed.items():
            if kind == 'file' and (eligible is None or path in eligible):
                if len(paths) == MAX_BATCH:
                    return False
                paths.append(path)
        if not paths:
            return False
        self.paths = tuple(paths)
        return True


def make_plan(snapshot, rows, paths):
    paths = tuple(paths)
    if not 1 <= len(paths) <= MAX_BATCH:
        raise ValueError('invalid selection')
    selected = set(paths)
    if len(selected) != len(paths):
        raise ValueError('invalid selection')
    # Validate visibility and identities only for paths in this plan.
    allowed = _allowed_rows(snapshot, rows, selected)
    if len(allowed) != len(selected):
        raise ValueError('invalid selection')
    folder = any(allowed[path] == 'directory' for path in paths)
    if folder and len(paths) != 1:
        raise ValueError('only one folder may be selected')
    items = tuple(SourceItem(path, snapshot['identities'].get(path) if not folder else None,
                             snapshot['mutationIdentities'][path]) for path in paths)
    return CopyPlan('folder' if folder else 'file' if len(items) == 1 else 'batch',
                    items, snapshot['directoryIdentity'],
                    None if folder else sum(item.expected[2] for item in items))


def selection_path_text(snapshot, rows, paths):
    """Copy the visible snapshot in selection order, one literal path per line."""
    plan = make_plan(snapshot, rows, paths)
    names = [item.path for item in plan.items]
    for name in names:
        # A line-oriented payload must not silently add a line or disguise a
        # path. Do not escape or normalize names into different filenames.
        if (not name.startswith('/') or any(ord(ch) < 32 or 127 <= ord(ch) <= 159
                or ch in '\u061c\u200e\u200f\u2028\u2029\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069'
                for ch in name)):
            raise ValueError('unsafe path list')
    return '\n'.join(names)
