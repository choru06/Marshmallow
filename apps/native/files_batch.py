"""Bounded selection, one-use approval and sequential recoverable trash moves."""
from dataclasses import dataclass
from uuid import uuid4

MAX_BATCH = 100


class Selection:
    def __init__(self):
        self.paths = ()

    def clear(self):
        self.paths = ()

    @staticmethod
    def allowed(store, snapshot, rows):
        if store is None or not snapshot.get('trashDirectoryIdentity'):
            return ()
        identities = snapshot.get('trashIdentities', {})
        result = []
        for row in rows:
            path = row['path']
            if row['kind'] != 'file' or path not in identities:
                continue
            try:
                store.source_path(path)
            except ValueError:
                continue
            result.append(path)
        return tuple(result)

    def toggle(self, path, allowed):
        if path not in allowed:
            return False
        if path in self.paths:
            self.paths = tuple(p for p in self.paths if p != path)
        elif len(self.paths) < MAX_BATCH:
            self.paths += (path,)
        else:
            return False
        return True

    def select_all(self, allowed):
        if not allowed or len(allowed) > MAX_BATCH:
            return False
        self.paths = tuple(allowed)
        return True


class BatchApproval:
    def __init__(self):
        self.pending = None

    def clear(self):
        self.pending = None

    @staticmethod
    def validated(store, tab, rows, paths):
        paths = tuple(paths)
        if not 1 <= len(paths) <= MAX_BATCH or len(set(paths)) != len(paths):
            return None
        allowed = set(Selection.allowed(store, tab.snapshot, rows))
        if not set(paths) <= allowed:
            return None
        return tuple((p, tab.snapshot['trashIdentities'][p], tab.snapshot['trashDirectoryIdentity'])
                     for p in paths)

    def prepare(self, store, tab, rows, paths):
        self.clear()
        args = self.validated(store, tab, rows, paths)
        if args is None:
            return ''
        token = uuid4().hex
        self.pending = token, tab, tab.snapshot, args
        return token

    def consume(self, store, tab, rows, paths, token):
        pending, self.pending = self.pending, None
        if pending is None:
            return None
        expected, owner, snapshot, args = pending
        if token != expected or tab is not owner or tab.snapshot is not snapshot:
            return None
        return args if args == self.validated(store, tab, rows, paths) else None


@dataclass(frozen=True)
class BatchResult:
    moved: int
    unattempted: int
    reason: str


def move_batch(store, args, cancel):
    """Stop on first ambiguity; do not roll back committed trash entries."""
    args = tuple(args)
    if not 1 <= len(args) <= MAX_BATCH or len({item[0] for item in args}) != len(args):
        raise ValueError('invalid batch')
    for index, item in enumerate(args):
        if cancel.is_set():
            return BatchResult(index, len(args) - index, 'cancelled')
        try:
            _, durable = store.trash(*item)
        except (OSError, ValueError, RuntimeError):
            # An exception can occur after rename, so the attempted file's
            # state is uncertain. Later files have not been touched.
            return BatchResult(index, len(args) - index - 1, 'uncertain')
        if not durable:
            return BatchResult(index + 1, len(args) - index - 1, 'sync')
    return BatchResult(len(args), 0, 'done')
