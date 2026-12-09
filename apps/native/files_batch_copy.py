"""Bounded, sequential regular-file copy using the existing copy engine."""
import os
from dataclasses import dataclass
from typing import Optional

from .files_copy import CopyCancelled, copy_file

MAX_BATCH = 100


@dataclass(frozen=True)
class BatchItem:
    path: str
    expected: tuple


@dataclass(frozen=True)
class BatchResult:
    status: str
    completed: tuple
    stopped: Optional[BatchItem]
    unattempted: tuple
    error_number: Optional[int] = None


def validate_plan(items, destination, destination_id):
    if not isinstance(items, (tuple, list)) or not 1 <= len(items) <= MAX_BATCH:
        raise ValueError('invalid batch size')
    if (not isinstance(destination, str) or not os.path.isabs(destination)
            or os.path.normpath(destination) != destination or '\0' in destination
            or not isinstance(destination_id, tuple) or len(destination_id) != 3
            or any(type(value) is not int for value in destination_id)):
        raise ValueError('invalid destination')
    plan = tuple(items)
    names = set()
    for item in plan:
        if (not isinstance(item, BatchItem) or not isinstance(item.path, str)
                or not os.path.isabs(item.path) or os.path.normpath(item.path) != item.path
                or '\0' in item.path or not isinstance(item.expected, tuple)
                or len(item.expected) != 5 or any(type(value) is not int for value in item.expected)
                or item.expected[2] < 0):
            raise ValueError('invalid source')
        name = os.path.basename(item.path)
        if not name or name in names:
            raise ValueError('duplicate or empty destination name')
        names.add(name)
    return plan


def copy_batch(items, destination, destination_id, cancel, progress=None, *, source_directory=None):
    """Copy in plan order; stop on first error or cancellation without rollback.

    Only completed copies are counted as published. A generic failure may need
    inspection, so the stopped item must not be retried automatically. Progress
    measures logical bytes, not durable publication; status is authoritative.
    The legacy cleanup-warning status includes post-publication sync failure.
    """
    plan = validate_plan(items, destination, destination_id)
    if source_directory is not None and (not isinstance(source_directory, tuple)
            or len(source_directory) != 3 or any(type(value) is not int for value in source_directory)
            or len({os.path.dirname(item.path) for item in plan}) != 1):
        raise ValueError('invalid source directory')
    kwargs = {} if source_directory is None else {'source_directory': source_directory}
    total = sum(item.expected[2] for item in plan)
    completed = []
    written = 0
    if progress is not None:
        progress(0, total)
    for index, item in enumerate(plan):
        if cancel.is_set():
            return BatchResult('cancelled', tuple(completed), None, plan[index:])
        report = None if progress is None else lambda count: progress(written + count, total)
        try:
            clean = copy_file(item.path, item.expected, destination, destination_id, cancel, report, **kwargs)
        except CopyCancelled:
            return BatchResult('cancelled', tuple(completed), item, plan[index + 1:])
        except FileExistsError as error:
            return BatchResult('collision', tuple(completed), item, plan[index + 1:], error.errno)
        except (OSError, ValueError, RuntimeError) as error:
            return BatchResult('check-required', tuple(completed), item, plan[index + 1:],
                               getattr(error, 'errno', None))
        completed.append(item)
        written += item.expected[2]
        if not clean:
            return BatchResult('cleanup-warning', tuple(completed), None, plan[index + 1:])
    return BatchResult('complete', tuple(completed), None, ())
