"""Bounded selection and immutable copy plans from visible file rows."""
from dataclasses import dataclass
from typing import Optional

from .files_batch_copy import MAX_BATCH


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


class CopySelection:
    def __init__(self, snapshot, rows):
        self.paths = ()
        self.allowed = {}
        if not snapshot.get('directoryIdentity'):
            return
        entries = snapshot.get('mutationIdentities', {})
        files = snapshot.get('identities', {})
        for row in rows:
            path, kind = row['path'], row['kind']
            if path in entries and (kind == 'directory' or (kind == 'file' and path in files)):
                self.allowed[path] = kind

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

    def select_all_files(self):
        paths = tuple(path for path, kind in self.allowed.items() if kind == 'file')
        if not 1 <= len(paths) <= MAX_BATCH:
            return False
        self.paths = paths
        return True


def make_plan(snapshot, rows, paths):
    paths = tuple(paths)
    allowed = CopySelection(snapshot, rows).allowed
    if (not 1 <= len(paths) <= MAX_BATCH or len(set(paths)) != len(paths)
            or any(path not in allowed for path in paths)):
        raise ValueError('invalid selection')
    folder = any(allowed[path] == 'directory' for path in paths)
    if folder and len(paths) != 1:
        raise ValueError('only one folder may be selected')
    items = tuple(SourceItem(path, snapshot['identities'].get(path) if not folder else None,
                             snapshot['mutationIdentities'][path]) for path in paths)
    return CopyPlan('folder' if folder else 'file' if len(items) == 1 else 'batch',
                    items, snapshot['directoryIdentity'],
                    None if folder else sum(item.expected[2] for item in items))
