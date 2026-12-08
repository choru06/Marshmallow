"""Bounded trash plans and sequential moves through either existing store."""
from dataclasses import dataclass
from typing import Optional

from .files_batch_copy import MAX_BATCH


def trash_candidates(snapshot, rows, supported, selected=None):
    if not snapshot.get('directoryIdentity'):
        return {}
    identities = snapshot.get('mutationIdentities', {})
    return {row['path']: identities[row['path']] for row in rows
            if (selected is None or row['path'] in selected)
            and row.get('canTrash') is True and row['path'] in identities and supported(row['path'])}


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


def move_trash_batch(store, plan, cancel):
    """Stop at the first cancellation boundary, error, or uncertain result."""
    if not 1 <= len(plan) <= MAX_BATCH or len({item[0] for item in plan}) != len(plan):
        raise ValueError('invalid batch size or duplicate entries')
    for index, item in enumerate(plan):
        if cancel.is_set():
            return TrashBatchResult('cancelled', index, len(plan) - index)
        try:
            result = store.put(*item)
        except (OSError, ValueError, RuntimeError):
            # Keep the attempted item separate from both confirmed and untouched files.
            result = 'moved-unconfirmed'
        remaining = len(plan) - index - 1
        if result == 'moved-unsynced':
            return TrashBatchResult('sync-warning', index + 1, remaining, item[0])
        if result != 'moved':
            return TrashBatchResult('check-required', index, remaining, item[0])
    return TrashBatchResult('complete', len(plan), 0)
