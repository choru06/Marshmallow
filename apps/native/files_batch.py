"""Bounded trash plans and sequential moves through either existing store."""
from dataclasses import dataclass
from typing import Optional

from .files_batch_copy import MAX_BATCH


def _trash_candidate_rows(snapshot, rows, supported, selected=None):
    if not snapshot.get('directoryIdentity'):
        return
    identities = snapshot.get('mutationIdentities', {})
    for row in rows:
        path = row['path']
        if ((selected is None or path in selected) and row.get('canTrash') is True
                and path in identities and supported(path)):
            yield path, identities[path]


def trash_candidates(snapshot, rows, supported, selected=None):
    return dict(_trash_candidate_rows(snapshot, rows, supported, selected))


def select_all_trash_files(snapshot, rows, selection, supported):
    # Only paths in the current selection's file domain count toward the
    # limit. Stop once failure is certain, without mutating the selection.
    selected = {path for path, kind in selection.allowed.items() if kind == 'file'}
    candidates = {}
    for path, identity in _trash_candidate_rows(snapshot, rows, supported, selected):
        candidates[path] = identity
        if len(candidates) > MAX_BATCH:
            return False
    return selection.select_all_files(candidates)


def make_trash_batch(snapshot, rows, paths, supported):
    if not 1 <= len(paths) <= MAX_BATCH or len(set(paths)) != len(paths):
        raise ValueError('invalid batch selection')
    candidates = trash_candidates(snapshot, rows, supported, set(paths))
    if len(candidates) != len(paths):
        raise ValueError('selection contains unsupported entries')
    return tuple((path, candidates[path], snapshot['directoryIdentity']) for path in paths)


@dataclass(frozen=True)
class TrashBatchResult:
    status: str
    moved: int
    unattempted: int
    check_path: Optional[str] = None
    error_number: Optional[int] = None


def move_trash_batch(store, plan, cancel):
    """Stop at the first cancellation boundary, error, or uncertain result."""
    if not 1 <= len(plan) <= MAX_BATCH or len({item[0] for item in plan}) != len(plan):
        raise ValueError('invalid batch size or duplicate entries')
    for index, item in enumerate(plan):
        if cancel.is_set():
            return TrashBatchResult('cancelled', index, len(plan) - index)
        remaining = len(plan) - index - 1
        try:
            result = store.put(*item)
        except (OSError, ValueError, RuntimeError) as error:
            # Failure may occur after the rename. Keep the attempted item
            # separate and forward only the errno, not the exception's paths.
            return TrashBatchResult('check-required', index, remaining, item[0],
                                    error.errno if isinstance(error, OSError) else None)
        if result == 'moved-unsynced':
            return TrashBatchResult('sync-warning', index + 1, remaining, item[0])
        if result != 'moved':
            return TrashBatchResult('check-required', index, remaining, item[0])
    return TrashBatchResult('complete', len(plan), 0)
