"""One-use approval and tab invalidation for explicit trash actions."""
from uuid import uuid4


def eligible(store, snapshot, rows, path):
    if store is None or not snapshot.get('trashDirectoryIdentity'):
        return False
    if path not in snapshot.get('trashIdentities', {}):
        return False
    if not any(row['path'] == path and row['kind'] == 'file' for row in rows):
        return False
    try:
        store.source_path(path)
    except ValueError:
        return False
    return True


class TrashApproval:
    def __init__(self):
        self.pending = None

    def clear(self):
        self.pending = None

    def prepare(self, store, tab, rows, path):
        self.clear()
        if not eligible(store, tab.snapshot, rows, path):
            return ''
        token = uuid4().hex
        self.pending = (token, tab, tab.snapshot, path)
        return token

    def consume(self, store, tab, rows, token):
        pending, self.pending = self.pending, None
        if pending is None:
            return None
        expected, owner, snapshot, path = pending
        if (token != expected or tab is not owner or tab.snapshot is not snapshot
                or not eligible(store, snapshot, rows, path)):
            return None
        return path, snapshot['trashIdentities'][path], snapshot['trashDirectoryIdentity']


def invalidate_trash_snapshots(tabs):
    # Tabs can share a cached snapshot. Replace rather than mutating it.
    for tab in tabs:
        tab.snapshot = dict(tab.snapshot, trashDirectoryIdentity=None, trashIdentities={})
